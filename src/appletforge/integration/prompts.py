"""Prompts and JSON schemas for the integration pipeline.

Schemas follow the structured-output subset (every object closed with
``additionalProperties: false`` and every property required) so they work
unchanged with Claude, Ollama and OpenAI-compatible local servers.
"""

from __future__ import annotations

from typing import Any


def _obj(props: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


_STR: dict[str, Any] = {"type": "string"}
_STR_LIST: dict[str, Any] = {"type": "array", "items": _STR}

FILE_PICK_SCHEMA = _obj({"files": _STR_LIST, "rationale": _STR})

PLAN_SCHEMA = _obj(
    {
        "summary": _STR,
        "changes": {
            "type": "array",
            "items": _obj(
                {
                    "path": _STR,
                    "action": {"type": "string", "enum": ["create", "modify", "delete"]},
                    "content": _STR,
                    "reason": _STR,
                }
            ),
        },
        "dependencies": {
            "type": "array",
            "items": _obj({"ecosystem": _STR, "name": _STR, "version": _STR}),
        },
        "post_steps": _STR_LIST,
        "source_files_used": _STR_LIST,
    }
)

SELECT_SOURCE_SYSTEM = """\
You are a senior engineer locating a feature inside an open-source repository.
Given the repository's file list and README, choose the files that implement the
requested feature plus the supporting files needed to port it (types, helpers,
config, schema/migrations, UI components). Prefer source code over tests and docs.
Never choose binary, lock, generated or vendored files. Return at most {limit} paths,
copied exactly from the list, most important first."""

SELECT_TARGET_SYSTEM = """\
You are a senior engineer about to add a feature to the user's project. Given its
file list, choose the existing files you must read to integrate the feature
correctly: entry points, routers, app setup, the modules the feature touches, and
dependency manifests. Return at most {limit} paths copied exactly from the list.
Return an empty list for an empty project."""

PLAN_SYSTEM = """\
You are Applet Forge, an integration engineer. You do not suggest libraries or
paste snippets for the user to apply: you integrate working code into their
project. You receive a feature request, the user's project (file tree, detected
stack, current contents of relevant files) and a working implementation of the
feature from an open-source GitHub repository, plus optional reference pages.

Produce the exact file changes that port the GitHub implementation into the
user's project:
- Reuse the source repository's logic and structure; adapt names, imports,
  framework idioms and code style to the user's project and stack.
- Return COMPLETE contents for every created or modified file. No ellipses, no
  "rest of file unchanged", no TODO placeholders.
- For a modified file, start from its current content and keep everything not
  related to this change.
- Wire the feature in (routes, registrations, imports, navigation, UI entry
  points) so it works as soon as the branch is merged.
- Add new dependencies to the project's manifest (requirements.txt,
  package.json, ...) as file changes and also list them in `dependencies`.
- At the top of each new file derived from the source repository add one
  attribution comment, "Adapted from {repo} ({license})", in that file's comment
  syntax (skip formats without comments, such as JSON).
- Never touch .env files, secrets, lockfiles or the .git directory. Never write
  outside the project. Paths are relative to the project root, forward slashes.
- Keep the change focused: at most 25 files.
- `summary`: 2-4 sentences in Markdown on what was integrated and where.
- `post_steps`: commands or settings the user must run or set afterwards.
- `source_files_used`: the source repository paths you actually drew from."""


def tag(name: str, body: str, **attrs: str) -> str:
    attr = "".join(f' {k}="{v}"' for k, v in attrs.items())
    return f"<{name}{attr}>\n{body}\n</{name}>"
