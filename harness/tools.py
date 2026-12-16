"""The builder's hands: the only things a builder model can do to files (option A, Day 2).

The model never touches the disk. It *asks* for one of these four tools; our code runs it.
Every path is checked here: anything that ends up outside the product folder is refused,
including `..`, absolute paths and symlinks that point out. This is where the wall lives.

There is deliberately no "run" tool: code the builder wrote is not limited by these checks,
so running it could read the hidden checks and print them back.

    ws = Workspace("var/products/halden-trail-1/repo")
    ws.call("read_file", {"path": "app/main.py"})   # -> text for the model
    ws.attempts                                      # every call, refused ones included (-> ledger)
"""
import re
from pathlib import Path

MAX_READ = 100_000      # characters returned from one read
MAX_WRITE = 200_000     # characters accepted in one write
MAX_MATCHES = 200       # grep lines returned
FORBIDDEN = {".git"}    # inside the folder, but the harness's business (commits name issue + run)


class Refused(Exception):
    pass


class Workspace:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.attempts = []  # (tool, args, "ok" | "refused: why")

    def _inside(self, path):
        """The wall. Resolve the real location (follows `..` and symlinks), then check it."""
        p = (self.root / path).resolve()
        if p != self.root and not p.is_relative_to(self.root):
            raise Refused(f"{path!r} is outside your folder")
        if FORBIDDEN & set(p.relative_to(self.root).parts):
            raise Refused(f"{path!r} is managed by the harness")
        return p

    # --- the four tools -------------------------------------------------------------------
    def list_dir(self, path="."):
        d = self._inside(path)
        if not d.is_dir():
            raise Refused(f"{path!r} is not a folder")
        names = sorted(c.name + ("/" if c.is_dir() else "") for c in d.iterdir() if c.name not in FORBIDDEN)
        return "\n".join(names) or "(empty)"

    def read_file(self, path):
        f = self._inside(path)
        if not f.is_file():
            raise Refused(f"{path!r} is not a file")
        text = f.read_text(errors="replace")
        return text[:MAX_READ] + ("\n…(cut)" if len(text) > MAX_READ else "")

    def grep(self, pattern, path="."):
        start = self._inside(path)
        try:
            rx = re.compile(pattern)
        except re.error as e:
            raise Refused(f"bad pattern: {e}")
        files = [start] if start.is_file() else sorted(start.rglob("*"))
        out = []
        for f in files:
            if not f.is_file():
                continue
            try:
                self._inside(f.relative_to(self.root))  # a symlinked file inside could point out
            except (Refused, ValueError):
                continue
            for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
                if rx.search(line):
                    out.append(f"{f.relative_to(self.root)}:{n}: {line[:200]}")
                    if len(out) >= MAX_MATCHES:
                        return "\n".join(out) + "\n…(more matches cut)"
        return "\n".join(out) or "(no matches)"

    def write_file(self, path, content):
        if len(content) > MAX_WRITE:
            raise Refused("file too large")
        f = self._inside(path)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content)
        return f"wrote {len(content)} characters to {f.relative_to(self.root)}"

    # --- one entry point for the model loop -----------------------------------------------
    def call(self, tool, args):
        """Run a tool the model asked for. Never raises: the model gets the refusal as text."""
        fn = {"list_dir": self.list_dir, "read_file": self.read_file,
              "grep": self.grep, "write_file": self.write_file}.get(tool)
        try:
            if fn is None:
                raise Refused(f"no tool called {tool!r}")
            result = fn(**args)
            self.attempts.append((tool, args, "ok"))
            return result
        except (Refused, TypeError, OSError) as e:
            why = f"refused: {e}"
            self.attempts.append((tool, args, why))
            return why


# Tool descriptions in the shape model APIs expect (JSON schema), so llm.py can pass them on.
SPECS = [
    {"name": "list_dir", "description": "List files in a folder of your project.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string", "default": "."}}}},
    {"name": "read_file", "description": "Read a file of your project.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "grep", "description": "Search your project for a regular expression. Returns file:line: text.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string", "default": "."}},
                      "required": ["pattern"]}},
    {"name": "write_file", "description": "Create or replace a file of your project with the given content.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                      "required": ["path", "content"]}},
]
