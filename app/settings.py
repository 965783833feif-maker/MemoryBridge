"""Shared storage boundary and optional, local-only configuration."""
from functools import cache
import json
import re
import unicodedata
import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DB_NAME = "memory.sqlite"
REGISTRY_ENABLED = os.environ.get("MEMORYBRIDGE_REGISTRY") == "1"


def data_home():
    home = Path.home().resolve()
    path = Path(os.environ.get("MEMORYBRIDGE_HOME", home / ".memorybridge")).expanduser()
    if not path.is_absolute() or path.is_symlink():
        raise ValueError("数据目录须为绝对路径且不能是符号链接")
    root = path.resolve()
    if root in (home, Path("/"), REPO) or REPO in root.parents:
        raise ValueError("请在源码目录之外选择独立数据目录")
    if any((p / ".git").exists() for p in (root, *root.parents) if p != home):
        raise ValueError("不能在 Git 仓库中存储数据")
    if root.exists():
        if not root.is_dir() or root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
            raise ValueError("请使用当前用户独享的目录，权限 700")
        for entry in root.iterdir():
            if entry.is_symlink() or not entry.is_file() or entry.stat().st_nlink != 1:
                raise ValueError("数据目录只允许独立的普通文件")
    return root


ROOT = data_home()
CLIENT_PATTERN = r"^[a-z][a-z0-9_-]{0,30}$"


def valid_client(value):
    return (isinstance(value, str) and value != "all"
            and re.fullmatch(CLIENT_PATTERN, value) is not None)


def registry_sources():
    """Source locations come only from the owner's local rules, never RPC arguments."""
    sources = local_rules().get("registry", {})
    kinds = {"configs", "skills", "plugins", "plugin_caches", "tool_caches"}
    if not isinstance(sources, dict):
        raise ValueError("registry 应为按客户端标识分组的对象")
    for client, groups in sources.items():
        if not valid_client(client) or not isinstance(groups, dict) or groups.keys() - kinds:
            raise ValueError("工具清单的客户端标识或目录类型无效")
        for paths in groups.values():
            if not isinstance(paths, list) or any(
                not isinstance(p, str) or not p.strip() or "\x00" in p
                or not (p.startswith("~/") or Path(p).is_absolute())
                or ".." in Path(p).parts or not Path(p).name or Path(p) == Path("~")
                or p.startswith("~//")
                for p in paths
            ):
                raise ValueError("工具清单路径须为绝对路径或以 ~/ 开头")
    return sources


def compact_text(value):
    text = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"[\s\u200b-\u200f\ufeff_-]+", "", text)


def _valid_word(value):
    return isinstance(value, str) and 0 < len(value) <= 100 and bool(compact_text(value))


@cache
def local_rules():
    """Read a single snapshot per CLI invocation or MCP request."""
    path = ROOT / "rules.json"
    try:
        if path.is_symlink():
            raise ValueError
        try:
            info = path.stat()
        except FileNotFoundError:
            return {}
        if not path.is_file() or info.st_nlink != 1 or info.st_size > 65536:
            raise ValueError
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.keys() - {"topics", "tools", "sensitive_terms", "registry"}:
            raise ValueError
        for name in ("topics", "tools"):
            group = data.get(name, {})
            if not isinstance(group, dict):
                raise ValueError
            for key, words in group.items():
                if not _valid_word(key) or not isinstance(words, list) or not all(map(_valid_word, words)):
                    raise ValueError
        terms = data.get("sensitive_terms", [])
        if not isinstance(terms, list) or not all(map(_valid_word, terms)):
            raise ValueError
        normalized = tuple(dict.fromkeys(map(compact_text, terms)))
        if any(len(term) > 100 for term in normalized):
            raise ValueError
        data["sensitive_terms"] = normalized
        return data
    except (OSError, ValueError, RecursionError):
        raise ValueError("本地 rules.json 格式或权限异常，请参考示例") from None
