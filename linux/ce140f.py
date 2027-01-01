"""CE-140F disk drive emulation.

Copyright 2024 Wayne Venables / Codaris Computing (SharpManager)
Copyright 2026-2027 Christian Becker (SharpManager Reloaded)
Licensed under the Apache License, Version 2.0; see LICENSE and NOTICE in the top folder of the package.

Python port of CE140F.cs from SharpManager (Apache License 2.0). The pocket computer sends
disk commands as small frames; the first byte is the command number. process_command()
returns the reply and a capture flag: capture is True when the next frame from the pocket
computer is the data that belongs to this command (SAVE, PRINT #).

The "disk" is a folder of the computer. Differences to the original:

* File names are matched without regard to case and listed in capital letters (the pocket
  computers know only capitals, Linux file systems are case sensitive).
* Only plain file names inside the disk folder are accepted.
* SAVE replaces an existing file instead of overwriting its start, KILL deletes the file,
  and a missing file or an invalid file number is answered with an error reply instead of
  an exception.
* An error reply is the single status byte FF. The original sends FF 00; the pocket computers
  read only the first byte, so the Arduino waited ten seconds for the second one and then
  reported a timeout.
* PRINT # writes exactly what the pocket computer sends. A statement with several items sends
  one frame per item and a CR LF frame at the end; the original added a line break after every
  item, which split such a record into several lines.
* EOF, LOF and LOC are implemented from the frames the PC-1403 sends. How many bytes the pocket
  computer reads of each reply was measured with the firmware (EOF: 1 byte, LOF: status, 3 bytes
  and checksum, LOC: status, 1 byte, checksum and a zero byte); what the values mean is a guess.
* INPUT #n,A(*) (command 20) and INPUT #n,A$(*) (command 1F, same sequence, the elements are strings): the first reply is status 00, element, 00, sum, status 00 like INPUT #n. The pocket
  computer then sends one byte without a new device select: FF asks for the next element, 00 ends the array.
  The reply to FF has NO status byte in front: element, 00, sum from 0, status 00. Without an element left it is
  an empty element (00, sum 00, status 00); only the first request answers 1E (ERROR 8). Confirmed on a PC-1403H
  with STUDCAL.BAS on 12.12.2026; the format is taken from the Calc-U emulator (docs/reference/CALC-U-INPUT-ARRAY.md).
* A file name without extension arrives as "NAME." and is used as "NAME".
* NAME renames a file and COPY copies it; both refuse to replace an existing file.
* SET "X:FILE","P" protects a file (the file becomes read-only); a protected file can neither be
  overwritten nor deleted. The frame (0C, X, :, name, 00, attribute, checksum) was seen on a PC-1403.
"""

import os
import shutil
import stat

FIRST_FILE_NUMBER = 1           # the PC-E500 opens files with #1 (SAVE "X:NAME",A); the PC-1403 family starts at #2
MAX_FILE_HANDLES = 7            # open files, numbered #1 to #7 on the pocket computer
# Status of every failure: a status from 10 to FE gives ERROR 8 on the pocket computer, which is what a real CE-140F shows for a
# missing file, a file number that is not open and so on (measured 20 December 2026, docs/measurements/ce140f-real/ERRTEST-RESULTS.md).
# The status FF would give ERROR 1 (and "INSERT DISK INTO d:" for COPY). The pocket computer does not tell the codes 10 to FE apart.
FAILURE_STATUS = 0x10
ERROR_FRAME = bytes([FAILURE_STATUS])   # reply to an unknown or failed command: one status byte
DISK_FREE = 65000               # DSKF always reports this many bytes, as the original does

NEXT_NONE, NEXT_BINARY_SAVE, NEXT_TEXT_SAVE, NEXT_PRINT, NEXT_ARRAY = range(5)

END_OF_FILE = b"\x1a"            # end mark of a data file: the CE-140F writes it at CLOSE
END_OF_FILE_STATUS = 0x1E      # status of INPUT # behind the last element: the pocket computer shows ERROR 8

# Reply formats for LOC(n) with the value v. Measured on a PC-1403H (loctest_1403.log): the reply
# [0, 0, 1, 1] arrives without an error but the pocket computer shows 256, so it reads status, low byte, high byte,
# checksum (16 bit, little endian). That is format 1. The others are kept as a fallback: the pocket computer takes
# only part of a reply that does not fit, and the formats are tried one after the other, the next one after every
# reply that the firmware reports as too long ("accepted only N of M bytes"), until one is taken completely.
# LOC_FORMATS is defined after the helper functions below because it uses to_frame.


def checksum(data):
    return sum(data) & 0xFF


def to_frame(data):
    """A reply frame: a zero byte, the data and the checksum."""
    framed = b"\x00" + bytes(data)
    return framed + bytes([checksum(framed)])


def size_bytes(size):
    return bytes([size & 0xFF, (size >> 8) & 0xFF, (size >> 16) & 0xFF])


def result(success):
    return b"\x00" if success else ERROR_FRAME


def format_file_name(name):
    """File name as the pocket computer lists it: X:NAME....EXT with 8 + 3 characters."""
    base, extension = os.path.splitext(name)
    base = base.upper()[:8].ljust(8)
    extension = extension.lstrip(".").upper()[:3].ljust(3)
    return f"X:{base}.{extension} "


LOC_FORMATS = (
    lambda v: to_frame(bytes([v & 0xFF, (v >> 8) & 0xFF])),   # status, low byte, high byte, checksum (measured)
    lambda v: bytes([0, 0, v & 0xFF, v & 0xFF]),              # status, 0, value, checksum (the old default)
    lambda v: bytes([0, v & 0xFF, v & 0xFF]),                 # status, value, checksum
    lambda v: bytes([0, v & 0xFF]),                           # status, value
    lambda v: bytes([v & 0xFF]),                              # the value only
    lambda v: to_frame(bytes([v & 0xFF])) + b"\x00",          # status, value, checksum, zero (the first attempt)
)


ITEM_LIMIT = 80            # the longest item that INPUT # gets; the rest of a longer one is the next item


class _FileBytes:
    """Reads a file byte by byte for the splitting into items. The end mark 1A counts as the end of the file and is never taken."""

    def __init__(self, handle):
        self.handle = handle

    def peek(self):
        value = self.handle.read(1)
        if value:
            self.handle.seek(-1, os.SEEK_CUR)
        return None if not value or value == END_OF_FILE else value

    def take(self):
        value = self.peek()
        if value is not None:
            self.handle.read(1)
        return value

    def skip_spaces(self):
        while self.peek() == b" ":
            self.take()

    def take_delimiter(self):
        """Takes a comma or a line end (CR LF, a lone CR and a lone LF are one line end each). True if there was one."""
        value = self.peek()
        if value == b",":
            self.take()
            return True
        if value in (b"\r", b"\n"):
            self.take()
            if value == b"\r" and self.peek() == b"\n":
                self.take()
            return True
        return False


def read_item(handle, numeric):
    """The next item of a file that INPUT # reads, and whether the end of the file is reached now. The drive decides where an
    item ends, like the real CE-140F did with the test files in the Calc-U documentation (section 5.3):

    - spaces in front of an item are skipped;
    - a string ends at a comma or a line end and keeps the spaces at its end; a number ends at a comma, a line end or a space,
      and the spaces behind a number belong to its delimiter (other text after the spaces is the next item);
    - a string that starts with a quote runs to the next quote, commas and line ends included, and the quotes are not part
      of it; spaces and one delimiter behind the closing quote are skipped, other text there is the next item. A quote anywhere
      else is an ordinary character, and a number does not treat quotes in a special way;
    - two delimiters in a row give an empty item, and an item has at most 80 characters (the rest is the next item);
    - after the delimiter the drive looks at the next byte: the end mark 1A or the end of the file makes the file end. A file
      that is empty or holds only the 1A gives one empty item first.
    """
    source = _FileBytes(handle)
    source.skip_spaces()
    item = bytearray()
    if not numeric and source.peek() == b'"':
        source.take()
        while len(item) < ITEM_LIMIT:
            value = source.take()
            if value is None:
                break                                  # no closing quote: the item runs to the end of the file
            if value == b'"':
                source.skip_spaces()
                source.take_delimiter()
                break
            item += value
        else:
            return bytes(item), False                  # cut at 80 characters
    else:
        while len(item) < ITEM_LIMIT:
            value = source.peek()
            if value is None:
                break
            if value in (b",", b"\r", b"\n"):
                source.take_delimiter()
                break
            if numeric and value == b" ":
                source.skip_spaces()
                source.take_delimiter()
                break
            item += source.take()
        else:
            return bytes(item), False                  # cut at 80 characters
    return bytes(item), source.peek() is None


class CE140F:
    def __init__(self, log=lambda text: None, debug=None):
        self.log = log                                  # always shown messages
        self.debug = debug or (lambda text: None)       # shown with the debug log only
        self._directory = None
        self.not_found_status = FAILURE_STATUS   # status byte of the reply to LOAD of a missing file (see README)
        self.array_by_item = True          # False: INPUT #n,A(*) answers one line like the original does
        self.input_by_item = True          # False: INPUT #n answers a whole line like the original does
        self.loc_format = 0                # index into LOC_FORMATS
        self.loc_auto = True               # try the next format after a reply that was too long
        self._last_command = None
        self._current = None
        self._handles = [None] * MAX_FILE_HANDLES
        self.reset()

    # ---------------------------------------------------------------- state

    @property
    def directory(self):
        return self._directory

    @directory.setter
    def directory(self, path):
        self._directory = path if path and os.path.isdir(path) else None

    def reset(self):
        """Closes everything and forgets the state of a running command."""
        for handle in self._handles:
            if handle is not None:
                self._finish(handle)
        if self._current is not None and not self._current.closed:
            try:
                self._current.close()
            except OSError:
                pass
        self._files = []
        self._file_index = 0
        self._current = None
        self._current_size = 0
        self._handles = [None] * MAX_FILE_HANDLES
        self._ended = [False] * MAX_FILE_HANDLES   # EOF of a file that is read: set when an item was read and 1A or the end follows
        self._next = NEXT_NONE
        self._previous = b""
        self._array_handle = None             # the file INPUT #n,A(*) is reading
        self._array_number = 0                # its number
        self._array_numeric = False           # numbers (command 20) or strings (command 1F)
        self.unknown_command = False          # the last command was not known (the app logs its frame)

    @staticmethod
    def _protected(path):
        """True for a file that SET "...","P" has made read-only."""
        return bool(path) and os.path.exists(path) and not os.stat(path).st_mode & stat.S_IWUSR

    @staticmethod
    def _finish(handle):
        """Closes a numbered file. A file that was opened for OUTPUT or APPEND gets the end mark 1A at CLOSE, also an
        empty one: the real CE-140F does so (measured on 12.12.2026, docs/measurements/ce140f-real/)."""
        try:
            if not handle.closed and handle.writable():
                handle.write(END_OF_FILE)
            handle.close()
        except OSError:
            pass

    @staticmethod
    def _remove_end_mark(path):
        """APPEND continues in front of the 1A of the file; the real drive overwrites it."""
        if path and os.path.isfile(path):
            size = os.path.getsize(path)
            if size:
                with open(path, "rb") as stream:
                    stream.seek(size - 1)
                    last = stream.read(1)
                if last == END_OF_FILE:
                    os.truncate(path, size - 1)

    def _close_current(self):
        """Closes the current file unless it is one of the numbered files (they stay open until CLOSE)."""
        if self._current is not None:
            if all(self._current is not handle for handle in self._handles):
                self._current.close()
            self._current = None

    # ------------------------------------------------------------- commands

    def process_command(self, data):
        """Returns (reply bytes, capture)."""
        reply = self._process(bytes(data))
        return reply, self._next != NEXT_NONE

    def _process(self, data):
        if self._next == NEXT_ARRAY:
            self._next = NEXT_NONE
            return self._array_continue(data)
        if not data:
            return ERROR_FRAME
        if self._next != NEXT_NONE:
            mode, self._next = self._next, NEXT_NONE
            if mode == NEXT_TEXT_SAVE:
                return self._save_write_line(data)
            if mode == NEXT_BINARY_SAVE:
                return self._save_write_binary(data)
            return self._print_write(data)

        self.debug(f"Disk Command #{data[0]:02X} ")
        self._last_command = data[0]
        self.unknown_command = False
        handler = self.COMMANDS.get(data[0])
        if handler is None:
            self.unknown_command = True
            self.log(f"Unknown disk command {data[0]:02X}")
            return ERROR_FRAME
        try:
            return handler(self, data)
        except IndexError:                # a frame that is shorter than the command needs
            self.log(f"Incomplete disk command {data[0]:02X}")
            return ERROR_FRAME

    # --- helpers

    @staticmethod
    def _name(data, start=3):
        name = data[start:start + 12].decode("latin-1").replace(" ", "")
        return name[:-1] if name.endswith(".") else name        # "DATA1." is the file DATA1

    def _valid(self, name):
        return bool(self._directory and name and os.path.basename(name) == name and name not in (".", ".."))

    def _find(self, name):
        """The existing file in the disk folder that matches name, ignoring case; None if there is none."""
        if not self._valid(name):
            return None
        for entry in os.listdir(self._directory):
            path = os.path.join(self._directory, entry)
            # files that older versions created as "DATA1." (with a dot) are still found as DATA1
            if entry.upper().rstrip(".") == name.upper() and os.path.isfile(path):
                return path
        return None

    def _path(self, name):
        """The path of a file that is written: the existing file or a new one with a capital name."""
        if not self._valid(name):
            return None
        return self._find(name) or os.path.join(self._directory, name.upper())

    def _handle_for(self, number, writing):
        """The open file with the given number, or an error message."""
        index = number - FIRST_FILE_NUMBER
        if index < 0 or index >= MAX_FILE_HANDLES:
            return None, f"Invalid file #{number}"
        handle = self._handles[index]
        if handle is None:
            return None, f"File #{number} not open"
        if writing is True and not handle.writable():
            return None, f"File #{number} not writable"
        if writing is False and not handle.readable():
            return None, f"File #{number} not readable"
        return handle, None

    # --- DSKF, FILES

    def command_disk_free(self, data):
        self.log(f"DSKF({data[1]}) = {DISK_FREE:,}")
        return to_frame(size_bytes(DISK_FREE))

    def command_files_init(self, data):
        self.log("FILES")
        self._file_index = 0
        self._files = []
        if self._directory:
            names = [name for name in os.listdir(self._directory)
                     if not name.startswith(".") and os.path.isfile(os.path.join(self._directory, name))]
            self._files = sorted(names, key=str.upper)[:255]
        return to_frame(bytes([len(self._files)]))

    def command_files_item(self, data, previous):
        self.debug("FILES " + ("<Previous>" if previous else "<Next>"))
        if not self._files:
            return ERROR_FRAME
        reply = to_frame(format_file_name(self._files[self._file_index]).encode("latin-1"))
        self._file_index += -1 if previous else 1
        self._file_index = max(0, min(self._file_index, len(self._files) - 1))
        return reply

    # --- LOAD

    def command_load_open(self, data):
        name = self._name(data)
        self.log(f'LOAD "{name}"')
        if not self._directory:
            self.log("No directory selected for drive.")
            return to_frame(b" " + size_bytes(0))
        path = self._find(name)
        self.debug(f"  {path}")
        if path is None:
            self.log(f'File "{name}" not found')
            return bytes([self.not_found_status])
        self._close_current()
        self._current = open(path, "rb")
        self._previous = b""
        return to_frame(b" " + size_bytes(os.path.getsize(path)))

    def command_load_read_byte(self, data):
        value = self._current.read(1) if self._current else b""
        return to_frame(value) if value else ERROR_FRAME

    def command_load_read_line(self, data):
        self.debug("Load text file line")
        line = bytearray()
        while True:
            value = self._current.read(1) if self._current else b""
            if value == b"\n":
                if self._previous == b"\r":
                    self._previous = value
                    continue                  # the LF of a CR LF pair is ignored
                value = b"\r"                 # a line ending with LF only (file made on Linux) ends like CR
            if not value:
                line.append(0x1A)             # end of file
                self._close_current()
                break
            self._previous = value
            line += value
            if value == b"\r":
                break                         # a line ends with CR
        return to_frame(line) + b"\x00"

    def command_load_binary(self, data):
        self.debug("Load binary file data")
        reply = bytearray(b"\x00")
        while self._current:
            block = self._current.read(256)
            if not block:
                break
            reply += block + bytes([checksum(block)])
        reply.append(0)
        self._close_current()
        return bytes(reply)

    # --- SAVE

    def command_save_open(self, data):
        name = self._name(data)
        self.log(f'SAVE "{name}"')
        if not self._directory:
            self.log("No directory selected for drive.")
            return result(False)
        path = self._path(name)
        if path is None:
            self.log(f'Invalid file name "{name}"')
            return result(False)
        self.debug(f"  {path}")
        if self._protected(path):
            self.log(f'File "{name}" is protected')
            return result(False)
        try:
            self._close_current()
            self._current = open(path, "wb")
        except OSError as exc:
            self.log(f"Error {exc}")
            return result(False)
        return result(True)

    def command_save_binary(self, data):
        self._current_size = data[2] + (data[3] << 8) + (data[4] << 16)
        self.debug(f"Save binary file (size {self._current_size:,})")
        self._next = NEXT_BINARY_SAVE
        return result(True)

    def command_save_text(self, data):
        self.debug("Save text file")
        if len(data) >= 3:
            # The PC-E500 opens the file with OPEN (as a numbered file) and names that number here: 16 nn chk.
            # The PC-1403 sends only 16 chk after its own "save open" (command 10).
            index = data[1] - FIRST_FILE_NUMBER
            if 0 <= index < MAX_FILE_HANDLES and self._handles[index] is not None:
                self._current = self._handles[index]
        self._next = NEXT_TEXT_SAVE
        return result(True)

    def _save_write_line(self, data):
        if self._current is None:
            return result(False)
        if data[0] == 0x1A:                   # end of the file
            self.log("Done.")
            self._close_current()
            return result(True)
        self._current.write(data[:-1])        # the last byte is the checksum
        self._current.flush()
        return result(True)

    def _save_write_binary(self, data):
        if self._current is None:
            return result(False)
        self._current.write(data[:-1])        # the last byte is the checksum
        self._current.flush()
        if self._current.tell() >= self._current_size:
            self.log("Done.")
            self._close_current()
        else:
            self._next = NEXT_BINARY_SAVE     # the next block follows
        return result(True)

    # --- OPEN, CLOSE, PRINT #, INPUT #, KILL

    def command_open(self, data):
        if not self._directory:
            self.log("No directory selected for drive.")
            return result(False)
        name = self._name(data)
        mode, number = data[15], data[16]
        index = number - FIRST_FILE_NUMBER
        mode_text = "INPUT" if mode == 1 else ("OUTPUT" if mode == 2 else "APPEND")
        self.log(f'OPEN "{name}" FOR {mode_text} AS #{number}')
        if index < 0 or index >= MAX_FILE_HANDLES:
            self.log(f"Invalid file #{number}")
            return result(False)
        if self._handles[index] is not None:
            self._finish(self._handles[index])
            self._handles[index] = None
        self._ended[index] = False                      # EOF is false directly after OPEN, even for an empty file
        path = self._find(name) if mode == 1 else self._path(name)
        if mode != 1 and self._protected(path):
            self.log(f'File "{name}" is protected')
            return result(False)
        try:
            if path is None:
                raise FileNotFoundError(f'File "{name}" not found')
            if mode == 1:
                self._handles[index] = open(path, "rb")
            elif mode == 2:
                self._handles[index] = open(path, "wb")
            elif mode == 3:
                self._remove_end_mark(path)
                self._handles[index] = open(path, "ab")
            else:
                self.log(f"Invalid file mode {mode}")
                return result(False)
        except OSError as exc:
            self.log(f"Error {exc}")
            return result(False)
        return result(True)

    def command_close(self, data):
        number = data[1]
        if number == 0xFF:
            # The Sharp sends this at the end of a program (also one that only printed): nothing to report when no file is open
            if any(handle is not None for handle in self._handles):
                self.log("CLOSE <All>")
            for index, handle in enumerate(self._handles):
                if handle is not None:
                    self._finish(handle)
                    self._handles[index] = None
        else:
            self.log(f"CLOSE #{number:02X}")
            index = number - FIRST_FILE_NUMBER
            if 0 <= index < MAX_FILE_HANDLES and self._handles[index] is not None:
                self._finish(self._handles[index])
                self._handles[index] = None
        return result(True)

    def command_print(self, data):
        number = data[1]
        self.log(f"PRINT #{number}")
        handle, problem = self._handle_for(number, writing=True)
        if problem:
            self.log(problem)
            return result(False)
        self._next = NEXT_PRINT
        self._current = handle
        return result(True)

    def _print_write(self, data):
        if self._current is None:
            return result(False)
        # A PRINT # statement sends one frame per item (text, zero byte, checksum) and finally a
        # frame with CR LF; everything is written as it arrives.
        self._current.write(data[:-2])                  # without the zero byte and the checksum
        self._current.flush()
        return result(True)

    def command_input(self, data):
        number = data[1]
        self.log(f"INPUT #{number}")
        handle, problem = self._handle_for(number, writing=False)
        if problem:
            self.log(problem)
            return result(False)
        if self.input_by_item:
            if self._ended[number - FIRST_FILE_NUMBER]:                    # the file has no more items: ERROR 8 on the pocket computer
                self.log(f"INPUT #{number}: the end of the file is reached")
                return bytes([END_OF_FILE_STATUS])
            item, self._ended[number - FIRST_FILE_NUMBER] = read_item(handle, data[0] in (0x14, 0x20))   # the pocket computer asks for one item per variable
            line = bytearray(item)
        else:
            line = bytearray()
            while True:
                value = handle.read(1)
                if not value:
                    break
                line += value
                if value == b"\n":
                    break                         # a line ends with LF
            self._note_end(number, handle)
        line.append(0)
        return to_frame(line) + b"\x00"

    def command_input_array(self, data):
        if not self.array_by_item:
            return self.command_input(data)
        number = data[1]
        self.log(f"INPUT #{number} ({'string array' if data[0] == 0x1F else 'array'})")
        handle, problem = self._handle_for(number, writing=False)
        if problem:
            self.log(problem)
            return result(False)
        self._array_handle = handle
        self._array_number = number
        self._array_numeric = data[0] == 0x20
        item = self._array_item()
        if item is None:
            self._array_handle = None
            return bytes([END_OF_FILE_STATUS])
        self._next = NEXT_ARRAY                     # the byte of the pocket computer that follows is captured
        return to_frame(item + b"\x00") + b"\x00"

    def _array_item(self):
        """The next element of the file, None when the file has none left (end of the file or the end mark 1A)."""
        index = self._array_number - FIRST_FILE_NUMBER
        if self._ended[index]:
            return None
        item, self._ended[index] = read_item(self._array_handle, self._array_numeric)
        return item

    def _note_end(self, number, handle):
        """After an item was read the drive looks at the next byte: the end mark 1A or the end of the file means that EOF is
        true from now on (the rule of the real CE-140F, also for a file that is empty or holds only the 1A: there EOF is false
        until the first INPUT #, which gives one empty item)."""
        following = handle.read(1)
        if following:
            handle.seek(-1, os.SEEK_CUR)
        if not following or following == END_OF_FILE:
            self._ended[number - FIRST_FILE_NUMBER] = True
    def _array_continue(self, data):
        """The frame after a reply: one byte. FF is answered with the next element and the byte after it is captured
        again; 00 ends the array (no reply). An empty frame means that the pocket computer sent nothing within the
        firmware wait time. The reply is empty then."""
        if not data:
            self.log("INPUT # (array): no continuation byte arrived")
            self._array_handle = None
            return b""
        self.log(f"INPUT # (array): continuation byte {data[0]:02X}"
                 + (f" (frame of {len(data)} bytes: {data.hex(' ').upper()})" if len(data) > 1 else ""))
        if data[0] != 0xFF:
            self._array_handle = None
            return b""
        item = self._array_item()
        if item is None:
            self.log("INPUT # (array): no more elements in the file, the reply is an empty element")
            item = b""
        reply = item + b"\x00"
        reply += bytes([sum(reply) & 255, 0])                   # the sum starts from 0, no status in front
        self.log(f"INPUT # (array): reply to FF is {reply.hex(' ').upper()}")
        self._next = NEXT_ARRAY
        return reply

    def command_kill(self, data):
        name = self._name(data)
        self.log(f'KILL "{name}"')
        path = self._find(name)
        if path is None:
            self.log(f'File "{name}" not found')
            return result(False)
        if self._protected(path):
            self.log(f'File "{name}" is protected')
            return result(False)
        try:
            os.remove(path)
        except OSError as exc:
            self.log(f"Error {exc}")
            return result(False)
        return result(True)

    # --- EOF, LOF, LOC, INIT

    def command_eof(self, data):
        handle, problem = self._handle_for(data[1], writing=None)
        if problem:
            self.log(problem)
            return result(False)
        if handle.readable() and not handle.writable():
            at_end = self._ended[data[1] - FIRST_FILE_NUMBER]                       # set by the INPUT # that read the last item
        else:
            at_end = handle.tell() >= os.fstat(handle.fileno()).st_size
        self.log(f"EOF(#{data[1]}) = {1 if at_end else 0}")
        return bytes([1 if at_end else 0])                       # the pocket computer reads exactly one byte

    def command_lof(self, data):
        handle, problem = self._handle_for(data[1], writing=None)
        if problem:
            self.log(problem)
            return result(False)
        handle.flush()
        length = os.fstat(handle.fileno()).st_size
        self.log(f"LOF(#{data[1]}) = {length}")
        return to_frame(size_bytes(length))

    def command_loc(self, data):
        handle, problem = self._handle_for(data[1], writing=None)
        if problem:
            self.log(problem)
            return result(False)
        position = handle.tell()
        # Measured on a real CE-140F with a PC-1403H (20 December 2026, docs/measurements/ce140f-real/LOCMEAS-RESULTS.txt):
        # a file that is written: the number of 256-byte records completely written (0 after OPEN, 1 after 256 bytes);
        # a file that is read: the number of the record that holds the next byte, counted from 1 (1 after OPEN, 2 after 256 bytes).
        sectors = position // 256 if handle.writable() else position // 256 + 1
        sectors = min(65535, sectors)
        index = self.loc_format % len(LOC_FORMATS)
        self.log(f"LOC(#{data[1]}) = {sectors} (position {position}, reply format {index + 1})")
        return LOC_FORMATS[index](sectors)

    def reply_rejected(self):
        """The firmware reports that the pocket computer did not take the whole reply of the last command."""
        if self._last_command == 0x1C and self.loc_auto:
            self.loc_format = (self.loc_format + 1) % len(LOC_FORMATS)
            self.log(f"LOC: the reply was too long, the next call uses reply format {self.loc_format + 1}")

    def command_name(self, data):
        """NAME "X:OLD" AS "X:NEW": the frame is 0B X: old name X: new name checksum (seen on a PC-1403)."""
        if len(data) < 29:
            raise IndexError("short NAME frame")
        old, new = self._name(data, 3), self._name(data, 17)
        self.log(f'NAME "{old}" AS "{new}"')
        source = self._find(old)
        if source is None:
            self.log(f'File "{old}" not found')
            return result(False)
        target = self._path(new)
        if target is None:
            self.log(f'Invalid file name "{new}"')
            return result(False)
        if os.path.exists(target) and not os.path.samefile(source, target):
            self.log(f'File "{new}" exists already')
            return result(False)
        try:
            os.rename(source, target)
        except OSError as exc:
            self.log(f"Error {exc}")
            return result(False)
        return result(True)

    def command_copy(self, data):
        """COPY "X:FROM" TO "X:TO": same frame layout as NAME; an existing target is not overwritten."""
        if len(data) < 29:
            raise IndexError("short COPY frame")
        source_name, target_name = self._name(data, 3), self._name(data, 17)
        self.log(f'COPY "{source_name}" TO "{target_name}"')
        source = self._find(source_name)
        if source is None:
            self.log(f'File "{source_name}" not found')
            return result(False)
        target = self._path(target_name)
        if target is None:
            self.log(f'Invalid file name "{target_name}"')
            return result(False)
        if os.path.exists(target):
            self.log(f'File "{target_name}" exists already')
            return result(False)
        try:
            shutil.copyfile(source, target)
        except OSError as exc:
            self.log(f"Error {exc}")
            return result(False)
        return result(True)

    def command_init(self, data):
        self.log('INIT is not supported: the disk is a folder of this computer')
        return result(False)

    def command_set(self, data):
        """SET "X:FILE","P": the attribute byte at the end of the frame is 1 for P (protect)."""
        name = self._name(data)
        attribute = data[16]
        self.log(f'SET "{name}",' + ('"P"' if attribute == 1 else f"{attribute}"))
        path = self._find(name)
        if path is None:
            self.log(f'File "{name}" not found')
            return result(False)
        try:
            mode = os.stat(path).st_mode
            if attribute == 1:
                os.chmod(path, mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
            else:
                os.chmod(path, mode | stat.S_IWUSR)
        except OSError as exc:
            self.log(f"Error {exc}")
            return result(False)
        return result(True)

    COMMANDS = {
        0x0B: command_name,
        0x0C: command_set,
        0x0D: command_copy,
        0x08: command_init,
        0x1A: command_eof,
        0x1B: command_lof,
        0x1C: command_loc,
        0x05: command_files_init,
        0x06: lambda self, data: self.command_files_item(data, False),
        0x07: lambda self, data: self.command_files_item(data, True),
        0x0E: command_load_open,
        0x17: command_load_read_byte,
        0x12: command_load_read_line,
        0x0F: command_load_binary,
        0x1D: command_disk_free,
        0x10: command_save_open,
        0x11: command_save_binary,
        0x16: command_save_text,
        0x03: command_open,
        0x04: command_close,
        0x0A: command_kill,
        0x13: command_input,      # INPUT #n, X$
        0x14: command_input,      # INPUT #n, X
        0x15: command_print,
        0x1F: command_input_array,   # INPUT #n,A$(*)
        0x20: command_input_array,   # INPUT #n,A(*)
    }
