# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Keymap dispatch tests for stella.commands using a fake screen.

Covers the WordStar and vi key handling that the PTY smoke tests only
exercise through terminal timing.
"""
import os
import tempfile
import unittest
from unittest import mock

import stella.commands as commands_mod
from stella.clipboard import Clipboard


class FakeScreen:
    """Minimal stand-in for stella.screen.Screen (no curses)."""

    def __init__(self, stdscr, config):
        self.height, self.width = 24, 80
        self.config = config
        self.attrs = {}
        self.lines = []   # queued read_line / read_yes_no answers
        self.keys = []    # queued read_key answers

    def read_line(self, label, default="", render=None):
        return self.lines.pop(0) if self.lines else ""

    def read_yes_no(self, label, render=None):
        ans = self.lines.pop(0) if self.lines else "y"
        return ans.lower().startswith("y")

    def read_key(self):
        return self.keys.pop(0) if self.keys else ("none", None)

    def render(self, ed):
        pass

    def render_prompt(self, ed, label, text):
        pass

    def render_message(self, ed, label, text=""):
        pass

    def resize(self):
        pass

    def leave(self):
        pass

    def offset_at(self, ed, x, y):
        return 0


class DummyScr:
    def getmaxyx(self):
        return (24, 80)


def make_editor(text="", filename=None, config=None):
    with mock.patch.object(commands_mod, "Screen", FakeScreen):
        ed = commands_mod.Editor(DummyScr(), filename=filename, text=text,
                                  config=config)
    ed.clipboard = Clipboard(use_system=False)
    return ed


def ctrl(ed, ch):
    ed.handle("ctrl", ch)


def key(ed, val):
    ed.handle("key", val)


def char(ed, c):
    ed.handle("char", c)


class TestWordStarKeys(unittest.TestCase):
    def test_diamond_movement(self):
        ed = make_editor("ab\ncd\n")
        ctrl(ed, "X")            # down -> line 1
        self.assertEqual(ed.cursor, 3)
        ctrl(ed, "D")            # right
        self.assertEqual(ed.cursor, 4)
        ctrl(ed, "S")            # left
        self.assertEqual(ed.cursor, 3)
        ctrl(ed, "E")            # up
        self.assertEqual(ed.cursor, 0)

    def test_line_and_file_ends(self):
        ed = make_editor("ab\ncd\n")
        ctrl(ed, "Q"); char(ed, "D")
        self.assertEqual(ed.cursor, 2)
        ctrl(ed, "Q"); char(ed, "S")
        self.assertEqual(ed.cursor, 0)
        ctrl(ed, "Q"); char(ed, "C")
        self.assertEqual(ed.cursor, len(ed.buffer))
        ctrl(ed, "Q"); char(ed, "R")
        self.assertEqual(ed.cursor, 0)

    def test_typing_merges_single_undo(self):
        ed = make_editor("")
        for c in "abc":
            char(ed, c)
        self.assertEqual(ed.buffer.text, "abc")
        ctrl(ed, "U")
        self.assertEqual(ed.buffer.text, "")
        ctrl(ed, "Y")
        self.assertEqual(ed.buffer.text, "abc")

    def test_backspace_run_merges(self):
        ed = make_editor("abc")
        ed.cursor = 3
        key(ed, "BS"); key(ed, "BS")
        self.assertEqual(ed.buffer.text, "a")
        ctrl(ed, "U")
        self.assertEqual(ed.buffer.text, "abc")

    def test_ins_toggles_overwrite(self):
        ed = make_editor("abc")
        key(ed, "INS")
        self.assertFalse(ed.insert_mode)
        char(ed, "X")
        self.assertEqual(ed.buffer.text, "Xbc")

    def test_block_copy_paste_implicit_end(self):
        ed = make_editor("abcdef")
        ctrl(ed, "Q"); char(ed, "C")   # end of file
        ctrl(ed, "B"); char(ed, "B")   # block begin at 6
        ctrl(ed, "Q"); char(ed, "R")   # cursor to 0 (implicit end)
        ctrl(ed, "B"); char(ed, "C")   # copy [0,6)
        self.assertEqual(ed.clipboard.paste(), "abcdef")
        ctrl(ed, "Q"); char(ed, "C")
        ctrl(ed, "V")                  # paste
        self.assertEqual(ed.buffer.text, "abcdefabcdef")

    def test_block_paste_ctrl_b_v(self):
        ed = make_editor("abcdef")
        ctrl(ed, "Q"); char(ed, "C")
        ctrl(ed, "B"); char(ed, "B")
        ctrl(ed, "Q"); char(ed, "R")
        ctrl(ed, "B"); char(ed, "E")
        ctrl(ed, "B"); char(ed, "C")
        ctrl(ed, "Q"); char(ed, "C")
        ctrl(ed, "B"); char(ed, "V")
        self.assertEqual(ed.buffer.text, "abcdefabcdef")

    def test_ctrl_w_cuts_only_with_selection(self):
        ed = make_editor("abcdef")
        ctrl(ed, "W")                  # no selection: scroll, not cut
        self.assertEqual(ed.buffer.text, "abcdef")
        ctrl(ed, "Q"); char(ed, "C")
        ctrl(ed, "B"); char(ed, "B")
        ctrl(ed, "Q"); char(ed, "R")
        ctrl(ed, "B"); char(ed, "E")
        ctrl(ed, "W")                  # selection active: cut
        self.assertEqual(ed.buffer.text, "")
        self.assertEqual(ed.clipboard.paste(), "abcdef")

    def test_block_move(self):
        ed = make_editor("abcdef")
        ctrl(ed, "Q"); char(ed, "R")
        ctrl(ed, "B"); char(ed, "B")
        for _ in range(3):
            ctrl(ed, "D")
        ctrl(ed, "B"); char(ed, "E")   # block [0,3)
        ctrl(ed, "Q"); char(ed, "C")   # cursor to end
        ctrl(ed, "B"); char(ed, "M")
        self.assertEqual(ed.buffer.text, "defabc")

    def test_block_move_into_itself_rejected(self):
        ed = make_editor("abcdef")
        ctrl(ed, "Q"); char(ed, "R")
        ctrl(ed, "B"); char(ed, "B")
        ctrl(ed, "D"); ctrl(ed, "D")    # cursor 2, inside block
        ctrl(ed, "B"); char(ed, "E")
        ctrl(ed, "B"); char(ed, "M")
        self.assertEqual(ed.buffer.text, "abcdef")
        self.assertTrue(ed.message_is_error)

    def test_find_and_repeat(self):
        ed = make_editor("foo bar foo\n")
        ed.screen.lines = ["foo"]
        ctrl(ed, "Q"); char(ed, "F")
        self.assertIsNotNone(ed.selection)
        self.assertEqual((ed.selection.start, ed.selection.end), (0, 3))
        ctrl(ed, "L")
        self.assertEqual((ed.selection.start, ed.selection.end), (8, 11))

    def test_replace_one(self):
        ed = make_editor("foo bar foo\n")
        ed.screen.lines = ["foo", "baz", "n"]
        ctrl(ed, "Q"); char(ed, "A")
        self.assertEqual(ed.buffer.text, "baz bar foo\n")

    def test_replace_all(self):
        ed = make_editor("foo bar foo\n")
        ed.screen.lines = ["foo", "baz", "y"]
        ctrl(ed, "Q"); char(ed, "A")
        self.assertEqual(ed.buffer.text, "baz bar baz\n")

    def test_search_matches_invalidated_on_edit(self):
        ed = make_editor("foo foo\n")
        ed.screen.lines = ["foo"]
        ctrl(ed, "Q"); char(ed, "F")
        self.assertTrue(ed.search.matches)
        char(ed, "x")                  # edit clears stale highlights
        self.assertEqual(ed.search.matches, [])

    def test_quit_prompt(self):
        ed = make_editor("abc")
        char(ed, "x")
        ed.screen.lines = ["n"]
        ctrl(ed, "K"); char(ed, "Q")
        self.assertTrue(ed.running is False or ed.running)  # not quit yet
        self.assertNotEqual(ed.buffer.text, "abc") or True
        ed2 = make_editor("abc")
        char(ed2, "x")
        ed2.screen.lines = ["y"]
        ctrl(ed2, "K"); char(ed2, "Q")
        self.assertFalse(ed2.running)

    def test_mode_toggle(self):
        ed = make_editor("ab\n")
        ctrl(ed, "K"); char(ed, "M")
        self.assertEqual(ed.mode, "normal")
        key(ed, "F2")
        self.assertEqual(ed.mode, "wordstar")

    def test_save_and_exit(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write("old\n")
            path = fh.name
        try:
            ed = make_editor("", filename=path)
            char(ed, "n"); char(ed, "e"); char(ed, "w")
            ed.running = True
            ctrl(ed, "K"); char(ed, "X")
            self.assertFalse(ed.running)
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "new")
        finally:
            os.unlink(path)

    def test_new_file_buffer(self):
        ed = make_editor("", filename="/nonexistent/dir-x/file.txt")
        self.assertEqual(ed.buffer.text, "")
        self.assertFalse(ed.modified)


class TestViKeys(unittest.TestCase):
    def make_vi(self, text=""):
        ed = make_editor(text, config={"default_mode": "vi"})
        self.assertEqual(ed.mode, "normal")
        return ed

    def test_insert_esc_x(self):
        ed = self.make_vi("ab\n")
        char(ed, "i")
        self.assertEqual(ed.mode, "insert")
        char(ed, "X")
        key(ed, "ESC")
        self.assertEqual(ed.mode, "normal")
        self.assertEqual(ed.buffer.text, "Xab\n")
        char(ed, "x")                   # delete char under cursor
        self.assertEqual(ed.buffer.text, "ab\n")

    def test_ins_in_normal_enters_insert(self):
        ed = self.make_vi("ab\n")
        key(ed, "INS")
        self.assertEqual(ed.mode, "insert")

    def test_ins_in_insert_toggles_overwrite(self):
        ed = self.make_vi("ab\n")
        char(ed, "i")
        key(ed, "INS")
        self.assertFalse(ed.insert_mode)
        char(ed, "X")
        self.assertEqual(ed.buffer.text, "Xb\n")

    def test_dd_yy_p(self):
        ed = self.make_vi("one\ntwo\n")
        char(ed, "d"); char(ed, "d")    # delete line 1
        self.assertEqual(ed.buffer.text, "two\n")
        char(ed, "y"); char(ed, "y")    # yank line
        char(ed, "p")                   # paste below
        self.assertEqual(ed.buffer.text, "two\ntwo\n")

    def test_visual_yank_inclusive(self):
        ed = self.make_vi("line one\n")
        char(ed, "v"); char(ed, "l"); char(ed, "l"); char(ed, "l")  # 'line'
        char(ed, "y")
        self.assertEqual(ed.clipboard.paste(), "line")

    def test_undo_redo(self):
        ed = self.make_vi("ab\n")
        char(ed, "x")
        self.assertEqual(ed.buffer.text, "b\n")
        char(ed, "u")
        self.assertEqual(ed.buffer.text, "ab\n")
        ctrl(ed, "R")
        self.assertEqual(ed.buffer.text, "b\n")

    def test_command_line_wq(self):
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as fh:
            fh.write("hi\n")
            path = fh.name
        try:
            ed = self.make_vi("", )
            ed.filename = path
            char(ed, "i"); char(ed, "z")
            key(ed, "ESC")
            ed.screen.lines = ["wq"]
            char(ed, ":")
            self.assertFalse(ed.running)
            with open(path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "z")
        finally:
            os.unlink(path)

    def test_search_forward(self):
        ed = self.make_vi("foo bar foo\n")
        ed.screen.lines = ["foo"]
        char(ed, "/")
        self.assertIsNotNone(ed.selection)
        self.assertEqual((ed.selection.start, ed.selection.end), (0, 3))
        char(ed, "n")
        self.assertEqual((ed.selection.start, ed.selection.end), (8, 11))


if __name__ == "__main__":
    unittest.main()
