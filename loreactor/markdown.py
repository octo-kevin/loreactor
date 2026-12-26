"""Mask Markdown examples without shifting the line numbers of the original source."""

import re


def prose(lines):
    """A small lexical filter. Never interpret fenced code as headings or declarations."""
    fence = None
    for line in lines:
        if fence is not None:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + r"{" + str(len(fence)) + r",}\s*", line):
                fence = None
            yield ""
            continue
        opening = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if opening:
            fence = opening[1]
            yield ""
        else:
            yield line
