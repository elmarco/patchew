#!/usr/bin/env python3
#
# Copyright 2016 Red Hat, Inc.
#
# Authors:
#     Fam Zheng <famz@redhat.com>
#
# This work is licensed under the MIT License.  Please see the LICENSE file or
# http://opensource.org/licenses/MIT.

from __future__ import annotations

import email
import email.utils
import email.header
import email.parser
import datetime
import re
from rest_framework.fields import DateTimeField
from email.message import EmailMessage, Message
from typing import Any, Dict, List, Optional, Tuple, Union, overload


def _parse_header(header: str) -> str:
    r = ""
    for h, c in email.header.decode_header(header):
        if isinstance(h, bytes):
            h = h.decode(c or "utf-8", "replace")
        r += h
    if "\n" in r:
        r = " ".join([x.strip() for x in r.splitlines()])
    return r


def parse_address(addr_str: str) -> Tuple[str, str]:
    name, addr = email.utils.parseaddr(addr_str)
    name = _parse_header(name)
    return name, addr


def _addr_fmt_text(name: str, addr: str) -> str:
    if name:
        return "%s <%s>" % (name, addr)
    else:
        return addr


def addr_db_to_rest(obj: Union[List[str], Tuple[str, str]]) -> Dict[str, str]:
    if obj[0] != obj[1]:
        return {"name": obj[0], "address": obj[1]}
    else:
        return {"address": obj[1]}


def decode_payload(m: Union[EmailMessage, Message]) -> str:
    payload: bytes = m.get_payload(decode=True)  # type: ignore[assignment]
    charset = m.get_content_charset()
    try:
        return payload.decode(charset or "utf-8", errors="replace")
    except Exception:
        if charset != "utf-8":
            # Still fall back from non-utf-8 to utf-8
            return payload.decode("utf-8")
        else:
            raise


class MboxMessage:
    """Helper class to process mbox"""

    def __init__(self, m: str) -> None:
        self._m = email.parser.Parser().parsestr(m)
        self._status: Dict[str, Any] = {}
        self._mbox = m

    def get_mbox(self) -> str:
        return self._mbox

    def get_subject(
        self,
        upper: bool = False,
        strip_tags: bool = False,
        suppress_re: Optional[str] = None,
        strip_re: bool = False,
    ) -> str:
        """Process and return subject of the message.
        upper: convert subject to upper case.
        strip_tags: remove all the leading [xxx] tags
        suppress_re: a subject str to compare to, if ours is the same or
        only to prepend Re:, return an empty str
        strip_re: drop leading "Re:" prefixes"""

        def do_strip_tags(t: str) -> str:
            while t.startswith("[") and "]" in t:
                t = t[t.find("]") + 1 :].strip()
            return t

        r = _parse_header(self._m["subject"])
        if upper:
            r = r.upper()
        if strip_tags:
            r = do_strip_tags(r)

        if suppress_re or strip_re:
            while r.upper().startswith("RE:"):
                r = r[3:].strip()
            if strip_re:
                return r
            if suppress_re and suppress_re == r:
                return "Re: ..."
        return r

    def get_from(self, text: bool = False) -> Union[Tuple[str, str], str]:
        name, addr = parse_address(self._m["from"])
        name = name or addr
        if text:
            return _addr_fmt_text(name, addr)
        return name, addr

    def _get_addr_list(
        self, field: str, text: bool
    ) -> Union[List[Tuple[str, str]], str]:
        ret: List[Any] = []
        headers = self._m.get_all(field, [])
        parsed_headers = (_parse_header(x) for x in headers)
        addrs = email.utils.getaddresses(parsed_headers)
        for name, addr in addrs:
            name = name or addr
            if not addr:
                continue
            if text:
                ret.append(_addr_fmt_text(name, addr))
            else:
                ret.append((name, addr))
        if text:
            return ", ".join(ret)
        return ret

    def get_to(self, text: bool = False) -> Union[List[Tuple[str, str]], str]:
        return self._get_addr_list("to", text)

    def get_cc(self, text: bool = False) -> Union[List[Tuple[str, str]], str]:
        return self._get_addr_list("cc", text)

    def clean_message_id(self, msgid: Optional[str]) -> Optional[str]:
        if not msgid:
            return msgid
        if msgid.startswith("<"):
            msgid = msgid[1 : msgid.find(">")]
        else:
            for x in msgid.split("\n"):
                if x.startswith("<") and x.endswith(">"):
                    msgid = x[1:-1]
                    break
            else:
                return None
        msgid = msgid.replace("_", "._5F")
        msgid = msgid.replace("/", "._2F")
        return msgid

    def get_in_reply_to(self) -> Optional[str]:
        msgid = self._m["in-reply-to"]
        if not msgid:
            refs = self._m["references"]
            if refs:
                msgid = refs.split()[-1]
        return self.clean_message_id(msgid)

    def get_date(
        self, timestamp: bool = False
    ) -> Optional[Union[datetime.datetime, float]]:
        tup = email.utils.parsedate_tz(self._m["date"])
        if tup:
            stamp = email.utils.mktime_tz(tup)
            if timestamp:
                return stamp
            return datetime.datetime.utcfromtimestamp(stamp)
        return None

    def get_message_id(self) -> Optional[str]:
        return self.clean_message_id(self._m["message-id"])

    def get_prefixes(self, upper: bool = False) -> List[str]:
        """Return tags extracted from the leading "[XXX] [YYY ZZZ]... in subject"""
        r = []
        s = self.get_subject(upper=upper, strip_re=True)
        while s.startswith("[") and "]" in s:
            t = s[1 : s.find("]")]
            for k in t.split(" "):
                r.append(k)
            if "]" in s:
                s = s[s.find("]") + 1 :].strip()
        return r

    def get_version(self) -> int:
        v = 1
        for tag in self.get_prefixes(True):
            if tag.startswith("PATCH"):
                tag = tag[5:]
            if tag.startswith("V"):
                try:
                    v = int(tag[1:])
                except:
                    pass
        return v

    def find_tags(self, *tags: str) -> set[str]:
        """Return intersection of *tags is present in this message"""
        s = set([x.upper() for x in tags])
        return s.intersection(self.get_prefixes(upper=True))

    def get_body(self) -> str:
        def _get_message_text(m: Message[str, str]) -> str:
            if self._m.is_multipart():
                payload = m.get_payload()
            else:
                payload = m.get_payload(decode=True)
            body = ""
            if (
                m.get_content_type() == "text/plain"
                or m.get_content_type() == "application/octet-stream"
            ):
                body = decode_payload(m)
            elif isinstance(payload, list):
                for p in payload:
                    if not isinstance(p, str):
                        body += _get_message_text(p)
            return body

        body = _get_message_text(self._m)
        return body

    def get_preview(self, maxchar: int = 1000) -> str:
        r = ""
        quote = False
        for l in self.get_body().splitlines():
            if l.startswith(">"):
                if not quote:
                    r += "..."
                    quote = True
                continue
            quote = False
            r += l
            if len(r) >= 1000:
                break
        return r

    def _find_line(self, pattern: str) -> Optional[str]:
        rexp = re.compile(pattern)
        for l in self.get_body().splitlines():
            if rexp.match(l):
                return l
        return None

    def get_reviewed_by(self) -> Optional[Tuple[str, str]]:
        """Try to find a "Reviewed-by:" line in message body"""
        prefix = "Reviewed-by:"
        r = self._find_line("^" + prefix + ".*>$")
        if r:
            return email.utils.parseaddr(r[len(prefix) :].strip())
        else:
            return None

    def get_num(self) -> Tuple[Optional[int], Optional[int]]:
        cur: Optional[int] = None
        total: Optional[int] = None
        for tag in self.get_prefixes():
            if "/" in tag:
                try:
                    n, m = tag.split("/")
                    cur, total = int(n), int(m)
                    break
                except Exception:
                    pass
        return cur, total

    def is_reply(self) -> bool:
        return self.get_subject(upper=True, strip_tags=True).startswith("RE:")

    def set_status(self, st: str, val: Any) -> None:
        self._status[st] = val

    def get_status(self, st: str, default: Any = None) -> Any:
        return self._status.get(st, default)

    def get_status_by_prefix(self, pref: str) -> Dict[str, Any]:
        return dict([(k, v) for k, v in self._status.items() if k.startswith(pref)])

    def _has_lines(self, text: str, *lines: str) -> bool:
        i = 0
        for l in text.splitlines():
            if i == len(lines):
                break
            if l.startswith(lines[i]):
                i += 1
        return i == len(lines)

    def is_patch(self) -> bool:
        """Return true if the email body is a patch"""
        body = self.get_body()
        if self.get_subject().startswith("Re:"):
            return False
        return (
            self._has_lines(body, "---", "diff ", "index ", "---", "+++", "@@")
            or self._has_lines(body, "---", "diff ", "index ", "GIT binary patch")
            or self._has_lines(body, "---", "diff ", "old mode ", "new mode ")
            or self._has_lines(body, "---", "+++", "@@")
            or self._has_lines(body, "---", "diff ", "rename from", "rename to")
        )

    def is_series_head(self) -> bool:
        """Create and return a Series from Message if it is one, otherwise
        return None"""
        if self.get_subject().startswith("Re:"):
            return False
        c, t = self.get_num()
        if (c, t) == (None, None) and self.is_patch():
            return True
        if c == 0:
            return True
        return False

    def get_json(self) -> Dict[str, Any]:
        """Return the JSON format of the mbox"""
        msg: Dict[str, Any] = {}
        msg["message_id"] = self.get_message_id()
        msg["in_reply_to"] = self.get_in_reply_to() or ""
        date = self.get_date()
        assert date is None or isinstance(date, datetime.datetime)
        msg["date"] = DateTimeField().to_representation(date) if date else None
        msg["subject"] = self.get_subject()
        # get_from/get_to/get_cc with text=False return tuples/lists
        sender = self.get_from(text=False)
        assert isinstance(sender, tuple)
        msg["sender"] = addr_db_to_rest(sender)
        to_addrs = self.get_to(text=False)
        cc_addrs = self.get_cc(text=False)
        assert isinstance(to_addrs, list) and isinstance(cc_addrs, list)
        msg["recipients"] = [addr_db_to_rest(x) for x in (to_addrs + cc_addrs)]
        msg["mbox"] = self.get_mbox()
        return msg
