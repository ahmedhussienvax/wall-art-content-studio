"""Bounded ordinary-file reads for local editor and conflict projections."""
import os
import stat

from .store import decoded_document, rooted_path
from .transfer_store import direct


def editor_bytes(root, relative, maximum=1024 * 1024):
    path = direct(rooted_path(root, relative))
    expected = path.lstat()
    if not stat.S_ISREG(expected.st_mode) or expected.st_nlink != 1 or expected.st_size > maximum:
        raise ValueError('Editor input must be a bounded regular file without links.')
    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        if (not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1 or opened.st_size > maximum
                or (opened.st_dev, opened.st_ino) != (expected.st_dev, expected.st_ino)):
            raise ValueError('Editor input changed identity before reading.')
        content = stream.read(maximum + 1)
    if len(content) > maximum:
        raise ValueError('Editor input grew beyond its byte limit.')
    return content


def editor_document(root, relative, maximum=1024 * 1024):
    return decoded_document(editor_bytes(root, relative, maximum), str(relative))
