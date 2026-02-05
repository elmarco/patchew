#!/usr/bin/env python3
#
# Copyright 2018 Red Hat, Inc.
#
# Authors:
#     Fam Zheng <famz@redhat.com>
#
# This work is licensed under the MIT License.  Please see the LICENSE file or
# http://opensource.org/licenses/MIT.

from __future__ import annotations

import re
from collections import OrderedDict
from typing import TYPE_CHECKING, Any, Iterator, Optional, Union

from django.core.exceptions import PermissionDenied
from django.http import (
    Http404,
    HttpRequest,
    HttpResponse,
    HttpResponseBadRequest,
    HttpResponseForbidden,
)
from django.shortcuts import render
from django.urls import path, re_path, reverse
from django.utils.decorators import method_decorator
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from api.models import Message, Project, QueuedSeries, WatchedQuery
from api.search import SearchEngine
from event import declare_event, emit_event, register_handler
from mod import PatchewModule, www_authenticated_op
from www.views import render_series_list_page

if TYPE_CHECKING:
    from django.contrib.auth.models import User
    from django.db.models import QuerySet
    from api.models import Result


class MaintainerModule(PatchewModule):
    """Project maintainer related tasks"""

    name = "maintainer"

    def __init__(self) -> None:
        register_handler("ResultUpdate", self.on_result_update)
        register_handler("MessageQueued", self.on_queue_change)
        register_handler("MessageDropped", self.on_queue_change)
        register_handler("SeriesComplete", self.on_series_complete)
        register_handler("SeriesMerged", self.on_series_merged)
        register_handler("SeriesReviewed", self.on_series_reviewed)
        declare_event(
            "MessageQueued",
            message="Message added",
            name="Name of the updated queue",
            user="Owner of the queue",
            queue="Queue that message is being added to",
        )
        declare_event(
            "MessageDropped",
            message="Message that has been dropped",
            user="Owner of the queue",
            queue="Queue that message is being removed from",
        )

    def _add_to_queue(self, user: User, msgs: list[Message], queue: str) -> None:
        for m in msgs:
            q, created = QueuedSeries.objects.get_or_create(
                user=user, message=m, name=queue
            )
            if created:
                emit_event("MessageQueued", user=user, message=m, queue=q)

    def _drop_all_from_queue(self, query: QuerySet[QueuedSeries]) -> None:
        events = [{"user": q.user, "message": q.message, "queue": q} for q in query]
        query.delete()
        for ev in events:
            emit_event("MessageDropped", **ev)

    def _drop_from_queue(
        self, user: User, msgs: Union[list[Message], QuerySet[Message]], queue: str
    ) -> None:
        query = QueuedSeries.objects.filter(user=user, message__in=msgs, name=queue)
        self._drop_all_from_queue(query)

    def _update_watch_queue(self, series: Message) -> None:
        for wq in WatchedQuery.objects.all():
            se = SearchEngine([wq.query], wq.user)
            if se.query_test_message(series):
                self._add_to_queue(wq.user, [series], "watched")
            else:
                self._drop_from_queue(wq.user, [series], "watched")

    def on_queue_change(
        self, evt: str, user: User, message: Message, queue: QueuedSeries
    ) -> None:
        # Handle changes to e.g. "-nack:me"
        if queue != "watched":
            self._update_watch_queue(message)

    def on_result_update(
        self, evt: str, obj: Any, old_status: str, result: Result
    ) -> None:
        if not isinstance(obj, Message):
            return
        if result == obj.git_result and result.status != result.PENDING:  # type: ignore[attr-defined]
            # By the time of git result update we should have calculated
            # maintainers so redo the watched queue
            self._update_watch_queue(obj)

    def on_series_complete(self, evt: str, project: Project, series: Message) -> None:
        self._update_watch_queue(series)

    def on_series_reviewed(self, evt: str, series: Message) -> None:
        # Handle changes to "is:reviewed"
        self._update_watch_queue(series)

    def on_series_merged(self, evt: str, project: Project, series: Message) -> None:
        # This is a bit of a hack for now.  We probably should hide merged
        # series more aggressively, but I am not sure how to handle that
        # efficiently in the database.
        query = QueuedSeries.objects.filter(
            message=series, name__in=["accept", "reject"]
        )
        self._drop_all_from_queue(query)
        # Handle changes to "is:merged"
        self._update_watch_queue(series)

    def _update_review_state(
        self, request: HttpRequest, project: str, message_id: str, accept: bool
    ) -> None:
        msg = Message.objects.find_series(message_id, project)
        if not msg:
            raise Http404("Series not found")
        if accept:
            to_create, to_delete = "accept", "reject"
        else:
            to_create, to_delete = "reject", "accept"
        self._drop_from_queue(request.user, [msg], to_delete)  # type: ignore[arg-type]
        self._add_to_queue(request.user, [msg], to_create)  # type: ignore[arg-type]

    def _delete_review(
        self, request: HttpRequest, project: str, message_id: str
    ) -> None:
        msg = Message.objects.find_series(message_id, project)
        if not msg:
            raise Http404("Series not found")
        r = QueuedSeries.objects.filter(
            user=request.user, message=msg, name__in=["accept", "reject"]
        )
        self._drop_all_from_queue(r)

    def _update_merge_state(
        self, request: HttpRequest, project: str, message_id: str, is_merged: bool
    ) -> Optional[HttpResponseForbidden]:
        s = Message.objects.find_series(message_id, project)
        if not s:
            raise Http404("Series not found")
        if not s.project.maintained_by(request.user):
            return HttpResponseForbidden()
        if is_merged:
            s.set_merged()
        else:
            s.is_merged = False
            s.save()
        return None

    @method_decorator(www_authenticated_op)
    def www_view_mark_as_merged(
        self, request: HttpRequest, project: str, message_id: str
    ) -> Optional[HttpResponseForbidden]:
        return self._update_merge_state(request, project, message_id, True)

    @method_decorator(www_authenticated_op)
    def www_view_clear_merged(
        self, request: HttpRequest, project: str, message_id: str
    ) -> Optional[HttpResponseForbidden]:
        return self._update_merge_state(request, project, message_id, False)

    @method_decorator(www_authenticated_op)
    def www_view_mark_accepted(
        self, request: HttpRequest, project: str, message_id: str
    ) -> None:
        return self._update_review_state(request, project, message_id, True)

    @method_decorator(www_authenticated_op)
    def www_view_mark_rejected(
        self, request: HttpRequest, project: str, message_id: str
    ) -> None:
        return self._update_review_state(request, project, message_id, False)

    @method_decorator(www_authenticated_op)
    def www_view_clear_reviewed(
        self, request: HttpRequest, project: str, message_id: str
    ) -> None:
        return self._delete_review(request, project, message_id)

    @method_decorator(www_authenticated_op)
    def www_view_add_to_queue(
        self, request: HttpRequest, project: str, message_id: str
    ) -> Optional[HttpResponseBadRequest]:
        m = Message.objects.find_series(message_id, project)
        if not m:
            raise Http404("Series not found")
        queue = request.POST.get("queue")
        if not queue or re.match(r"[^_a-zA-Z0-9\-]", queue):
            return HttpResponseBadRequest("Invalid queue name")
        self._add_to_queue(request.user, [m], queue)  # type: ignore[arg-type]
        return None

    @method_decorator(www_authenticated_op)
    def www_view_search_drop_from_queue(
        self, request: HttpRequest, queue: str, project: str
    ) -> Optional[HttpResponseBadRequest]:
        po = Project.objects.filter(name=project).first()
        if not po:
            raise Http404("Project not found")
        if not queue or re.match(r"[^_a-zA-Z0-9\-]", queue):
            return HttpResponseBadRequest("Invalid queue name")
        q = request.POST.get("q")
        se = SearchEngine(["queue:" + queue, q], request.user)  # type: ignore[list-item]
        self._drop_from_queue(
            request.user, se.search_series(Message.objects.series_heads(po.id)), queue  # type: ignore[arg-type]
        )
        return None

    @method_decorator(www_authenticated_op)
    def www_view_drop_from_queue(
        self, request: HttpRequest, queue: str, project: str, message_id: str
    ) -> None:
        m = Message.objects.find_series(message_id, project)
        if not m:
            raise Http404("Series not found")
        self._drop_from_queue(request.user, [m], queue)  # type: ignore[arg-type]

    def query_queue(
        self, request: HttpRequest, project: str, name: str, can_be_empty: bool = False
    ) -> QuerySet[Message]:
        if not request.user.is_authenticated:
            raise PermissionDenied()

        q = QueuedSeries.objects.filter(user=request.user, name=name)
        if not can_be_empty and not q.first():
            raise Http404("Queue not found")
        po = Project.objects.filter(name=project).first()
        if not po:
            raise Http404("Project not found")
        message_ids = q.values("message_id")
        return Message.objects.series_heads(po.id).filter(id__in=message_ids)  # type: ignore[return-value, union-attr]

    def www_download_queue_mbox(
        self, request: HttpRequest, project: str, name: str
    ) -> HttpResponse:
        query = self.query_queue(request, project, name).filter(is_complete=True)
        mbox_list: list[bytes] = []
        for s in query:
            mbox_list.extend(s.get_mboxes_with_tags())
        mbox = b"\n".join(mbox_list)
        return HttpResponse(mbox, content_type="text/plain")

    def www_view_queue(
        self, request: HttpRequest, project: str, name: str
    ) -> HttpResponse:
        query = self.query_queue(request, project, name, can_be_empty=True)
        if name == "watched":
            # TODO: make the WatchedQuery per-project
            wq = WatchedQuery.objects.filter(user=request.user).first()
            q = wq.query if wq else ""
            se = SearchEngine([q], request.user)
            if not se.project():
                q = "project:" + project + " " + q
        else:
            q = "project:" + project + " queue:" + name
        extra = {}
        if name == "accept":
            extra = {
                "button_text": "Remove merged patches",
                "button_data": {"q": "is:merged"},
                "button_url": reverse(
                    "search-drop-from-queue", kwargs={"project": project, "queue": name}
                ),
            }
        elif name not in ["reject", "watched"]:
            extra = {
                "button_text": "Remove accepted/merged/rejected patches",
                "button_data": {"q": "{is:merged review:me}"},
                "button_url": reverse(
                    "search-drop-from-queue", kwargs={"project": project, "queue": name}
                ),
            }
        return render_series_list_page(
            request,
            query,
            search=q,
            project=project,
            title='"' + name + '" queue',
            link_icon="fa fa-download",
            link_text="Download mbox",
            link_url=reverse(
                "maintainer_queue_mbox", kwargs={"project": project, "name": name}
            ),
            **extra,
        )

    def www_view_my_queues(
        self, request: HttpRequest, project: Optional[str] = None
    ) -> HttpResponse:
        if not request.user.is_authenticated:
            raise PermissionDenied()
        data: dict[int, dict[str, list[dict[str, str]]]] = {}
        q = QueuedSeries.objects.filter(user=request.user).order_by(
            "name", "message__date"
        )
        if project:
            po = Project.objects.filter(name=project).first()
            if not po:
                raise Http404("Project not found")
            q = q.filter(message__project=po)

        for pid, qn, msgid, subject in q.values_list(
            "message__project_id", "name", "message__message_id", "message__subject"
        ):
            data.setdefault(pid, {})
            data[pid].setdefault(qn, [])
            data[pid][qn].append({"message_id": msgid, "subject": subject})

        projects: OrderedDict[int, str] = OrderedDict()
        for p in Project.objects.filter(pk__in=data.keys()).order_by("name"):
            projects[p.id] = p.name

        return render(
            request, "my-queues.html", context={"data": data, "projects": projects}
        )

    def render_page_hook(
        self, request: HttpRequest, context_data: dict[str, Any]
    ) -> None:
        if request.user.is_authenticated and context_data.get("is_search"):
            q = WatchedQuery.objects.filter(user=request.user).first()
            search = context_data.get("search", "")
            if q and q.query.strip() == (search.strip() if search else ""):
                context_data["is_watched_query"] = True
            else:
                context_data.update(
                    {
                        "button_text": "Replace watched query" if q else "Watch query",
                        "button_data": {"q": context_data["search"]},
                        "button_url": reverse("maintainer_watch_query"),
                    }
                )

    @method_decorator(www_authenticated_op)
    def www_view_watch_query(
        self, request: HttpRequest
    ) -> Optional[HttpResponseBadRequest]:
        query = request.POST.get("q")
        if not query:
            return HttpResponseBadRequest("Invalid query")
        WatchedQuery.objects.update_or_create(
            defaults={"query": query}, user=request.user
        )
        return None

    def www_url_hook(self, urlpatterns: list[Any]) -> None:
        urlpatterns.append(
            re_path(
                r"^(?P<project>[^/]*)/(?P<message_id>.*)/mark-as-merged/",
                self.www_view_mark_as_merged,
                name="mark-as-merged",
            )
        )
        urlpatterns.append(
            re_path(
                r"^(?P<project>[^/]*)/(?P<message_id>.*)/clear-merged/",
                self.www_view_clear_merged,
                name="clear-merged",
            )
        )
        urlpatterns.append(
            re_path(
                r"^(?P<project>[^/]*)/(?P<message_id>.*)/mark-as-accepted/",
                self.www_view_mark_accepted,
                name="mark-as-accepted",
            )
        )
        urlpatterns.append(
            re_path(
                r"^(?P<project>[^/]*)/(?P<message_id>.*)/mark-as-rejected/",
                self.www_view_mark_rejected,
                name="mark-as-rejected",
            )
        )
        urlpatterns.append(
            re_path(
                r"^(?P<project>[^/]*)/(?P<message_id>.*)/clear-reviewed/",
                self.www_view_clear_reviewed,
                name="clear-reviewed",
            )
        )
        urlpatterns.append(
            re_path(
                r"^(?P<project>[^/]*)/(?P<message_id>.*)/add-to-queue/",
                self.www_view_add_to_queue,
                name="add-to-queue",
            )
        )
        urlpatterns.append(
            re_path(
                r"^(?P<project>[^/]*)/(?P<message_id>.*)/drop-from-queue/(?P<queue>[^/]*)/",
                self.www_view_drop_from_queue,
                name="drop-from-queue",
            )
        )
        urlpatterns.append(
            re_path(
                r"^my-queues/(?P<project>[^/]*)/(?P<queue>[^/]*)/remove/",
                self.www_view_search_drop_from_queue,
                name="search-drop-from-queue",
            )
        )
        urlpatterns.append(
            re_path(
                r"^my-queues/(?P<project>[^/]*)/(?P<name>[^/]*)/$",
                self.www_view_queue,
                name="maintainer_queue",
            )
        )
        urlpatterns.append(
            re_path(
                r"^my-queues/(?P<project>[^/]*)/(?P<name>[^/]*)/mbox$",
                self.www_download_queue_mbox,
                name="maintainer_queue_mbox",
            )
        )
        urlpatterns.append(
            re_path(r"^my-queues/(?P<project>[^/]*)/$", self.www_view_my_queues)
        )
        urlpatterns.append(path("my-queues/", self.www_view_my_queues))
        urlpatterns.append(
            path(
                "watch-query/",
                self.www_view_watch_query,
                name="maintainer_watch_query",
            )
        )

    def prepare_message_hook(
        self, request: HttpRequest, message: Message, for_message_view: bool
    ) -> None:
        def link_queue(message: Message, queue: str, text: str) -> str:
            return format_html(
                '<a href="{}">{}</a>',
                reverse(
                    "maintainer_queue",
                    kwargs={"project": message.project, "name": queue},
                ),
                text,
            )

        if message.maintainers:
            message.extra_status.append(
                {
                    "icon": "fa-user",
                    "html": "Maintainers: %s" % ", ".join(message.maintainers),
                }
            )

        if not for_message_view or not request.user.is_authenticated:
            return
        if not message.is_series_head:
            return
        if message.is_merged:
            message.extra_ops.append(
                {
                    "url": reverse(
                        "clear-merged",
                        kwargs={
                            "message_id": message.message_id,
                            "project": message.project.name,
                        },
                    ),
                    "icon": "eraser",
                    "title": "Clear merged state",
                }
            )
        else:
            message.extra_ops.append(
                {
                    "url": reverse(
                        "mark-as-merged",
                        kwargs={
                            "message_id": message.message_id,
                            "project": message.project.name,
                        },
                    ),
                    "icon": "code-branch fa-flip-vertical",
                    "title": "Mark series as merged",
                }
            )
        accepted = False
        rejected = False
        queues = []
        for r in QueuedSeries.objects.filter(user=request.user, message=message):
            if r.name == "accept":
                message.extra_status.append(
                    {
                        "icon": "fa-check",
                        "html": format_html(
                            "The series is {}",
                            link_queue(message, "accept", "marked for merging"),
                        ),
                    }
                )
                accepted = True
            elif r.name == "reject":
                message.extra_status.append(
                    {
                        "icon": "fa-times",
                        "html": format_html(
                            "The series is {}",
                            link_queue(message, "reject", "marked as rejected"),
                        ),
                    }
                )
                rejected = True
            else:
                queues.append(r.name)
                message.extra_ops.append(
                    {
                        "url": reverse(
                            "drop-from-queue",
                            kwargs={
                                "queue": r.name,
                                "message_id": message.message_id,
                                "project": message.project.name,
                            },
                        ),
                        "icon": "times",
                        "title": "Drop from queue '%s'" % r.name,
                    }
                )
        if not accepted:
            message.extra_ops.append(
                {
                    "url": reverse(
                        "mark-as-accepted",
                        kwargs={
                            "message_id": message.message_id,
                            "project": message.project.name,
                        },
                    ),
                    "icon": "check",
                    "title": "Mark series as accepted",
                }
            )
        if not rejected:
            message.extra_ops.append(
                {
                    "url": reverse(
                        "mark-as-rejected",
                        kwargs={
                            "message_id": message.message_id,
                            "project": message.project.name,
                        },
                    ),
                    "icon": "times",
                    "title": "Mark series as rejected",
                }
            )
        if accepted or rejected:
            message.extra_ops.append(
                {
                    "url": reverse(
                        "clear-reviewed",
                        kwargs={
                            "message_id": message.message_id,
                            "project": message.project.name,
                        },
                    ),
                    "icon": "eraser",
                    "title": "Clear review state",
                }
            )

        if queues:
            queue_links = (link_queue(message, x, x) for x in queues)
            message.extra_status.append(
                {
                    "icon": "fa-bookmark",
                    "html": mark_safe(
                        "The series is queued in: %s" % ", ".join(queue_links)
                    ),
                }
            )
        for q in (
            QueuedSeries.objects.filter(user=request.user).values("name").distinct()
        ):
            qn = q["name"]
            if qn in queues + ["reject", "accept"]:
                continue
            message.extra_ops.append(
                {
                    "url": reverse(
                        "add-to-queue",
                        kwargs={
                            "message_id": message.message_id,
                            "project": message.project.name,
                        },
                    ),
                    "args": {"queue": qn},
                    "icon": "bookmark",
                    "title": "Add to '%s' queue" % qn,
                }
            )

        message.extra_ops.append(
            {
                "url": reverse(
                    "add-to-queue",
                    kwargs={
                        "message_id": message.message_id,
                        "project": message.project.name,
                    },
                ),
                "get_prompt": {"queue": "What is the name of the new queue?"},
                "icon": "bookmark",
                "title": "Add to new queue...",
            }
        )
