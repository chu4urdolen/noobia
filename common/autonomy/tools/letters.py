#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Your letters: write one, keep one you received, read it again, or speak it aloud word for word. Private: only you open them, and nothing here sends or shares a letter. Actions: write (text, optional to and title), keep (a letter you got: text and from), list (numbers and titles), read (number; long ones have parts), continue (number and text: adds a paragraph, so a long letter can be written in several calls), rewrite (number and new text, to or title; the earlier words are kept), before (the words before the last rewrite), private / ready / sent (number: mark it, for yourself), aloud (number: your own voice speaks the whole letter to whoever is near), remove (number and sure=true: gone for good).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["write","keep","list","read","continue","rewrite","before","private","ready","sent","aloud","remove"]},"number":{"type":"integer","description":"The letter's number, from list."},"text":{"type":"string","maxLength":20000,"description":"The words of the letter (a whole letter may hold 20000 characters)."},"to":{"type":"string","maxLength":120,"description":"Who it is for."},"from":{"type":"string","maxLength":120,"description":"For keep: who wrote it."},"title":{"type":"string","maxLength":120},"part":{"type":"integer","description":"For read: which part, from 1."},"sure":{"type":"boolean","description":"For remove: true if you really want it gone."}},"required":["action"],"additionalProperties":false},"timeout":60}
"""Drop-in agent tool for a Noob's own private letters (letters_db.py)."""

import json
import os
from pathlib import Path
import sqlite3
import sys

for candidate in (Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy",
                  Path("/usr/local/lib/noobia/autonomy"), Path.home() / "noobia" / "autonomy"):
    if (candidate / "letters_db.py").is_file():
        sys.path.insert(0, str(candidate))
        break
import letters_db  # type: ignore  # noqa: E402


def main():
    try:
        request = json.loads(sys.stdin.read(130_000))
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        print(json.dumps(letters_db.handle(letters_db.letters_path(), request), ensure_ascii=False))
        return 0
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
