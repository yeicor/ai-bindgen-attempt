"""
Header dependency graph builder for C/C++ projects.
"""

from __future__ import annotations
import os
from pathlib import Path
import re
import logging
from collections import defaultdict, Counter, deque
from typing import Callable, override
from ai_bindgen.origin.api import OriginConfig
from ai_bindgen.origin.api_result import CodeChunkFile, Dependency, OriginAnalysis

# Setup logging
logger = logging.getLogger(__name__)

# -----------------------
# Regex / tokenizers
# -----------------------
_INCLUDE_RE = re.compile(r'^\s*#\s*include\s*([<"])([^">]+)[>"].*?$')
_DEFINE_LINE_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)(?:\s+(.*\S))?\s*$")
_DEFINE_FUNC_DETECT_RE = re.compile(r"^\s*#\s*define\s+[A-Za-z_]\w*\s*\(")
_UNDEF_RE = re.compile(r"^\s*#\s*undef\s+([A-Za-z_]\w*)\s*$")
_INCLUDE_NEXT_RE = re.compile(r"^\s*#\s*include_next\b")
_TOKEN_RE = re.compile(
    (
        r"\s*(?:"
        r"(?P<int>0[xX][0-9a-fA-F]+|0[oO][0-7]+|0[bB][01]+|\d+)"
        r"|(?P<op>\|\||&&|==|!=|>=|<=|[!()+\-*/%<>])"
        r"|(?P<ident>[A-Za-z_]\w*)"
        r")"
    )
)

# -----------------------
# One-time warnings for unsupported features (with refs)
# -----------------------
_issued_warnings: set[str] = set()
_UNSUPPORTED_FEATURES = {
    "function_like_macros": (
        "Function-like macros (macros with parameters) are not parsed; they are ignored. "
        + "They may change code semantics and conditional expressions.",
        "https://en.cppreference.com/w/cpp/preprocessor/replace",
    ),
    "token_pasting": (
        "Token-pasting operator '##' is not supported; code using '##' in macros is not analyzed.",
        "https://en.cppreference.com/w/cpp/preprocessor/operator",
    ),
    "stringizing": (
        "The stringizing operator '#' inside macro definitions is not supported for semantic parsing.",
        "https://en.cppreference.com/w/cpp/preprocessor/operator",
    ),
    "variadic_macros": (
        "Variadic macros (using '...') are not supported for semantic parsing.",
        "https://en.cppreference.com/w/cpp/preprocessor/replace",
    ),
    "include_next": (
        "#include_next is not supported by this static analyzer; include resolution will fall back to normal rules.",
        "https://gcc.gnu.org/onlinedocs/cpp/Include-Next.html",
    ),
    "complex_if_expr": (
        (
            (
                "Some #if expressions could not be fully evaluated by the analyzer; expressions are evaluated with a pragmatic "
                "parser supporting defined(), integers, &&, ||, !, comparisons and arithmetic. More complex constructs may be approximated."
            ),
        ),
        "https://en.cppreference.com/w/cpp/preprocessor/conditional",
    ),
}


def _issue_warning(key: str, sample: str | None = None):
    """Emit a one-time warning to stderr with a short reference and optional sample."""
    if key in _issued_warnings:
        return
    _issued_warnings.add(key)
    msg, ref = _UNSUPPORTED_FEATURES.get(key, ("Unsupported feature detected.", "https://en.cppreference.com/"))
    out = f"{msg}\nSee: {ref}"
    if sample:
        out += f"\nExample: {sample}"
    logger.warning(out)


# -----------------------
# Utilities
# -----------------------
def _to_int(tok: str) -> int:
    try:
        if tok.startswith(("0x", "0X")):
            return int(tok, 16)
        if tok.startswith(("0b", "0B")):
            return int(tok, 2)
        if tok.startswith(("0o", "0O")):
            return int(tok, 8)
        return int(tok, 10)
    except Exception:
        return 0


# -----------------------
# Tiny expression parser for #if evaluation
# -----------------------
class _ExprParser:
    tokens: list[re.Match[str]]
    i: int
    defs: dict[str, int]

    def __init__(self, s: str, defines: dict[str, int]):
        self.tokens = list(_TOKEN_RE.finditer(s))
        self.i = 0
        self.defs = defines

    def _peek(self) -> re.Match[str] | None:
        if self.i < len(self.tokens):
            return self.tokens[self.i]
        return None

    def _accept(self, kind: str, value: str | None = None) -> re.Match[str] | None:
        m = self._peek()
        if m is None:
            return None
        v = m.group(kind) if m.lastgroup == kind else None
        if v is None:
            return None
        if value is not None and v != value:
            return None
        self.i += 1
        return m

    def _accept_any(self, *ops: str) -> str | None:
        m = self._peek()
        if not m:
            return None
        if m.group("op") in ops:
            self.i += 1
            return m.group("op")
        return None

    def parse(self) -> int:
        val = self._parse_or()
        return 0 if val == 0 else 1

    def _parse_or(self) -> int:
        v = self._parse_and()
        while self._accept_any("||"):
            v = 1 if (v or self._parse_and()) else 0
        return v

    def _parse_and(self) -> int:
        v = self._parse_eq()
        while self._accept_any("&&"):
            v = 1 if (v and self._parse_eq()) else 0
        return v

    def _parse_eq(self) -> int:
        v = self._parse_rel()
        while True:
            if self._accept("op", "=="):
                v = 1 if (v == self._parse_rel()) else 0
            elif self._accept("op", "!="):
                v = 1 if (v != self._parse_rel()) else 0
            else:
                return v

    def _parse_rel(self) -> int:
        v = self._parse_add()
        while True:
            if self._accept("op", "<"):
                v = 1 if (v < self._parse_add()) else 0
            elif self._accept("op", ">"):
                v = 1 if (v > self._parse_add()) else 0
            elif self._accept("op", "<="):
                v = 1 if (v <= self._parse_add()) else 0
            elif self._accept("op", ">="):
                v = 1 if (v >= self._parse_add()) else 0
            else:
                return v

    def _parse_add(self) -> int:
        v = self._parse_mul()
        while True:
            if self._accept("op", "+"):
                v = v + self._parse_mul()
            elif self._accept("op", "-"):
                v = v - self._parse_mul()
            else:
                return v

    def _parse_mul(self) -> int:
        v = self._parse_unary()
        while True:
            if self._accept("op", "*"):
                v = v * self._parse_unary()
            elif self._accept("op", "/"):
                rhs = self._parse_unary()
                v = int(v / rhs) if rhs != 0 else 0
            elif self._accept("op", "%"):
                rhs = self._parse_unary()
                v = v % rhs if rhs != 0 else 0
            else:
                return v

    def _parse_unary(self) -> int:
        if self._accept("op", "!") is not None:
            return 0 if self._parse_unary() else 1
        return self._parse_primary()

    def _parse_primary(self) -> int:
        if self._accept("ident", "defined") is not None:
            if self._accept("op", "(") is not None:
                name = self._accept("ident")
                _ = self._accept("op", ")")
                return 1 if (name in self.defs) else 0
            else:
                name = self._accept("ident") or ""
                return 1 if (name in self.defs) else 0

        m = self._peek()
        if not m:
            return 0
        if m.group("int") is not None:
            self.i += 1
            return _to_int(m.group("int"))
        if m.group("ident") is not None:
            self.i += 1
            name = m.group("ident")
            return int(self.defs.get(name, 0))
        if self._accept("op", "(") is not None:
            v = self._parse_or()
            _ = self._accept("op", ")")
            return v
        return 0


def _eval_if_expr(expr: str, defines: dict[str, int]) -> int:
    try:
        # If expression contains characters we don't tokenize reliably (quotes, ?, @, etc.), emit a warning.
        if re.search(r"[\"\'\?\@]", expr):
            _issue_warning("complex_if_expr", sample=expr.strip()[:200])
        return _ExprParser(expr, defines).parse()
    except Exception:
        _issue_warning("complex_if_expr", sample=expr.strip()[:200])
        return 0


def _read_file_fast(path: str) -> list[str]:
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        return f.readlines()


def _resolve_include(token: str, includer_dir: str, include_dirs: list[str]) -> str | None:
    candidates = [os.path.join(includer_dir, token)] + [os.path.join(d, token) for d in include_dirs]
    for c in candidates:
        if os.path.exists(c):
            return os.path.realpath(c)
    return None


# -----------------------
# Quick pre-scan used to compute a deterministic processing order
# -----------------------
def _quick_pre_scan_includes(files: list[str], include_dirs: list[str], project_set: set[str]) -> dict[str, list[str]]:
    quick: dict[str, list[str]] = {f: [] for f in files}
    for f in files:
        dir_ = os.path.dirname(f)
        with open(f, "r", encoding="utf-8", errors="ignore") as file:
            for line in file:
                m = _INCLUDE_RE.match(line)
                if not m:
                    continue
                _ = m  # explicitly ignore unused variable
                token = m.group(2).strip()
                resolved = _resolve_include(token, dir_, include_dirs)
                if resolved and os.path.exists(resolved) and resolved in project_set:
                    # Avoid self-includes in quick pre-scan
                    if resolved != f:
                        quick[f].append(resolved)
    return quick


# -----------------------
# Per-file scan: includes, active/inactive info, defines, undefs; also detect unsupported features
# -----------------------
def _scan_file_full(path: str, include_dirs: list[str], defines: dict[str, int]) -> tuple[
    list[tuple[str, bool]],  # includes (resolved_or_token, is_system_like)
    list[tuple[str, bool]],  # includes_with_activity (resolved_or_token, active_bool)
    Counter[str],  # counts of raw include tokens (unused but returned)
    dict[str, int],  # found object-like defines (active only)
    list[str],  # found undefs (active only)
]:
    lines = _read_file_fast(path)
    counts: Counter[str] = Counter()
    found_defines: dict[str, int] = {}
    found_undefs: list[str] = []
    active_stack: list[bool] = [True]
    branch_taken_stack: list[bool] = [False]
    includes: list[tuple[str, bool]] = []
    includes_with_activity: list[tuple[str, bool]] = []
    dir_ = os.path.dirname(path)

    for line in lines:
        s = line.strip()
        # quick unsupported-feature detections (emit one-time warnings)
        if "##" in line:
            _ = _issue_warning("token_pasting", sample=line.strip()[:200])
        if "#include_next" in line:
            _ = _issue_warning("include_next", sample=line.strip()[:200])
        if "..." in line:
            _ = _issue_warning("variadic_macros", sample=line.strip()[:200])

        # handle conditionals (note: active stack controls whether defines/includes are recorded)
        if s.startswith("#"):
            after = s[1:].lstrip()
            if after.startswith("if "):
                expr = after[3:].strip()
                result_val: bool = bool(_eval_if_expr(expr, defines))
                active_stack.append(active_stack[-1] and result_val)
                branch_taken_stack.append(result_val)
                continue
            elif after.startswith("ifdef"):
                name = after[5:].strip()
                ifdef_val: bool = name in defines
                active_stack.append(active_stack[-1] and ifdef_val)
                branch_taken_stack.append(ifdef_val)
                continue
            elif after.startswith("ifndef"):
                name = after[6:].strip()
                ifndef_val: bool = name not in defines
                active_stack.append(active_stack[-1] and ifndef_val)
                branch_taken_stack.append(ifndef_val)
                continue
            elif after.startswith("elif"):
                expr = after[4:].strip()
                if len(active_stack) > 1:
                    already = branch_taken_stack[-1]
                    parent_active = active_stack[-2]
                    if not already and parent_active:
                        expr_val: bool = bool(_eval_if_expr(expr, defines))
                        active_stack[-1] = parent_active and expr_val
                        branch_taken_stack[-1] = expr_val
                    else:
                        active_stack[-1] = False
                continue
            elif after.startswith("else"):
                if len(active_stack) > 1:
                    parent_active: bool = active_stack[-2]
                    already: bool = branch_taken_stack[-1]
                    active_stack[-1] = parent_active and not already
                    branch_taken_stack[-1] = True
                continue
            elif after.startswith("endif"):
                if len(active_stack) > 1:
                    _ = active_stack.pop()
                    _ = branch_taken_stack.pop()
                continue

        active = active_stack[-1]

        # includes
        m = _INCLUDE_RE.match(line)
        if m:
            kind, token = m.group(1), m.group(2).strip()
            counts[token] += 1
            is_system = kind == "<"
            resolved = _resolve_include(token, dir_, include_dirs)
            if resolved:
                # Avoid self-includes in per-file scan
                if resolved != path:
                    includes.append((resolved, is_system))
                    includes_with_activity.append((resolved, active))
            else:
                includes.append((token, True))
                includes_with_activity.append((token, active))
            continue

        # undefs
        mu = _UNDEF_RE.match(line)
        if mu:
            if active:
                found_undefs.append(mu.group(1))
            continue

        # function-like macro detection (we don't parse these)
        if _DEFINE_FUNC_DETECT_RE.match(line):
            _ = _issue_warning("function_like_macros", sample=line.strip()[:200])
            continue

        # object-like defines
        m2 = _DEFINE_LINE_RE.match(line)
        if m2:
            name: str = m2.group(1)
            raw_val: str = (m2.group(2) or "").strip()
            # strip inline comments
            if "//" in raw_val:
                raw_val = raw_val.split("//", 1)[0].strip()
            if "/*" in raw_val:
                raw_val = raw_val.split("/*", 1)[0].strip()
            if raw_val == "":
                value = 1

            else:
                tok: str = raw_val.split()[0]
                value: int = 1
                try:
                    value = int(_to_int(tok))
                except Exception:
                    try:
                        value = int(_ExprParser(raw_val, defines).parse())
                    except Exception:
                        _ = _issue_warning("complex_if_expr", sample=raw_val.strip()[:200])
                        value = 1
            if active:
                found_defines[name] = value
            # warn if stringizing/hash appears inside value (indicative of more complex macro)
            if "#" in raw_val:
                _ = _issue_warning("stringizing", sample=line.strip()[:200])
            continue

    return includes, includes_with_activity, counts, found_defines, found_undefs


# -----------------------
# Tarjan SCC and leaf-first layering
# -----------------------
def _tarjan_scc(graph: dict[str, set[str]]) -> list[list[str]]:
    index = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    onstack: set[str] = set()
    sccs: list[list[str]] = []

    def strongconnect(v: str):
        nonlocal index
        indices[v] = index
        lowlink[v] = index
        index += 1
        stack.append(v)
        onstack.add(v)
        for w in graph.get(v, ()):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in onstack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            # Use comp.append directly, no type annotation needed
            while True:
                w = stack.pop()
                onstack.remove(w)
                comp.append(w)
                if w == v:
                    break
            sccs.append(comp)

    for v in graph.keys():
        if v not in indices:
            strongconnect(v)
    return sccs


# -----------------------
# Main analysis routine
# -----------------------
class CppNaiveOriginConfig(OriginConfig):
    """Configuration for C++ source language analysis."""

    exts: tuple[str, ...] = (".hxx", ".hpp", ".hh", ".h")
    """File extensions to consider as header files."""

    include_dirs: list[str] | None = None
    """Additional include directories to scan."""

    cli_defines: dict[str, int] | None = None
    """Initial macro definitions from command line."""

    allowlist: list[str] | None = None
    """List of regex patterns for allowlisting files (absolute paths)."""

    blacklist: list[str] | None = None
    """List of regex patterns for blacklisting files (absolute paths)."""

    max_passes: int = 12
    """Maximum number of passes for iterative macro resolution."""

    @override
    def _run_analysis(self) -> OriginAnalysis:
        # Normalize input paths and include_dirs
        input_paths = [os.path.realpath(p) for p in self.inputs]
        include_dirs_input = [os.path.realpath(p) for p in (self.include_dirs or [])]

        # Determine which inputs are files and which are directories
        input_files: list[str] = []
        input_dirs: list[str] = []
        for p in input_paths:
            if os.path.isfile(p):
                input_files.append(p)
            elif os.path.isdir(p):
                input_dirs.append(p)
            else:
                logger.warning(f"Input path does not exist or is not a file/dir: {p}")

        # Combine input directories with include directories, preserving order and deduplicating
        seen: set[str] = set()
        include_dirs_list: list[str] = []
        for d in input_dirs + include_dirs_input:
            dr = os.path.realpath(d)
            if dr not in seen:
                seen.add(dr)
                include_dirs_list.append(dr)

        # Compile allow/blacklist regexes
        allow_re, blacklist_re = self._compile_filters()

        # Initial CLI defines
        discovered_defines: dict[str, int] = dict(self.cli_defines or {})
        define_sources: dict[str, str] = {k: "<cli>" for k in (self.cli_defines or {})}

        # Discover project files across all include_dirs
        project_files_set = self._discover_project_files(include_dirs_list)
        # Add any explicitly specified input files (even if not found in include_dirs)
        for f in input_files:
            project_files_set.add(os.path.realpath(f))
        project_files = sorted(project_files_set)

        # Filter files based on allow/blacklist
        relevant_files = [f for f in project_files if self._is_relevant(f, allow_re, blacklist_re)]

        # Build dependency graph through iterative analysis
        final_graph, include_activity, include_weights = self._build_dependency_graph(
            project_files,
            project_files_set,
            include_dirs_list,
            discovered_defines,
            define_sources,
        )

        # Build the induced graph over the relevant (filtered) files
        relevant_set = set(relevant_files)
        induced_graph = {f: set(v for v in final_graph.get(f, []) if v in relevant_set) for f in relevant_files}

        # Break cycles and create DAG
        dag = self._break_cycles(induced_graph, include_activity, include_weights, final_graph)

        # Map each node to Dependency
        def short_id(path: str) -> str:
            # Try to relativize to each include_dir; pick shortest relative path not using '..'
            candidates: list[str] = []
            for inc_dir in include_dirs_list:
                try:
                    rel = os.path.relpath(path, inc_dir)
                    if not rel.startswith(".."):
                        candidates.append(rel.replace("\\", "/"))
                except Exception:
                    continue
            if candidates:
                # Pick the shortest candidate (by string length)
                return min(candidates, key=len)
            # If no candidate, fallback to full path
            return os.path.abspath(path).replace("\\", "/")

        # Build CodeChunkFile objects for all relevant files
        file_objs: dict[str, Dependency] = {}
        for node in relevant_files:
            id = short_id(node)
            print(f"Mapping file {node} to id {id}")
            file_objs[node] = Dependency(id=id, chunks=frozenset([CodeChunkFile(id=id, _path=Path(node))]))

        # Build dependencies mapping using CodeChunkFile objects
        dependencies_cc: dict[Dependency, frozenset[Dependency]] = {}
        for node in relevant_files:
            node_obj = file_objs[node]
            deps_objs = frozenset(file_objs[dep] for dep in dag.get(node, set()) if dep in file_objs)
            dependencies_cc[node_obj] = deps_objs

        return OriginAnalysis(dependencies=dependencies_cc)

    def _compile_filters(
        self,
    ) -> tuple[
        tuple[list[re.Pattern[str]], Callable[[str], bool]] | None,
        tuple[list[re.Pattern[str]], Callable[[str], bool]] | None,
    ]:
        """Compile allow/blacklist regex patterns."""
        allow_re: tuple[list[re.Pattern[str]], Callable[[str], bool]] | None = None
        if self.allowlist:
            try:
                patterns: list[re.Pattern[str]] = [re.compile(p) for p in self.allowlist]
                allow_re = (
                    patterns,
                    lambda path: any(p.search(path) for p in patterns),  # type: ignore[arg-type]
                )
            except re.error as e:
                raise ValueError(f"Invalid allowlist regex: {e}")

        blacklist_re: tuple[list[re.Pattern[str]], Callable[[str], bool]] | None = None
        if self.blacklist:
            try:
                patterns_b: list[re.Pattern[str]] = [re.compile(p) for p in self.blacklist]
                blacklist_re = (
                    patterns_b,
                    lambda path: any(p.search(path) for p in patterns_b),  # type: ignore[arg-type]
                )
            except re.error as e:
                raise ValueError(f"Invalid blacklist regex: {e}")

        return allow_re, blacklist_re

    def _discover_project_files(self, include_dirs_list: list[str]) -> set[str]:
        """Discover project files across all include directories."""
        project_files_set: set[str] = set()
        for inc in include_dirs_list:
            if not os.path.isdir(inc):
                continue
            for dirpath, _, filenames in os.walk(inc):
                for fn in filenames:
                    if fn.endswith(self.exts):
                        project_files_set.add(os.path.realpath(os.path.join(dirpath, fn)))
        return project_files_set

    def _is_relevant(
        self,
        path: str,
        allow_re: tuple[list[re.Pattern[str]], Callable[[str], bool]] | None,
        blacklist_re: tuple[list[re.Pattern[str]], Callable[[str], bool]] | None,
    ) -> bool:
        """Check if a file path is relevant based on allow/blacklist filters."""
        if allow_re:
            if not allow_re[1](path):
                return False
        if blacklist_re:
            if blacklist_re[1](path):
                return False
        return True

    def _build_dependency_graph(
        self,
        project_files: list[str],
        project_files_set: set[str],
        include_dirs_list: list[str],
        discovered_defines: dict[str, int],
        define_sources: dict[str, str],
    ) -> tuple[
        dict[str, set[str]],
        dict[tuple[str, str], bool],
        Counter[tuple[str, str]],
    ]:
        """Build dependency graph through iterative analysis."""
        # Quick pre-scan for deterministic processing order
        quick_includes = _quick_pre_scan_includes(project_files, include_dirs_list, project_files_set)

        # Calculate roots for processing order
        incoming: Counter[str] = Counter()
        for _src, targets in quick_includes.items():
            for t in targets:
                incoming[t] += 1
        roots = sorted([f for f in project_files if incoming.get(f, 0) == 0])
        if not roots and project_files:
            roots = [project_files[0]]

        def build_order():
            visited: set[str] = set()
            order: list[str] = []
            q = deque(sorted(roots))
            while q:
                n = q.popleft()
                if n in visited:
                    continue
                visited.add(n)
                order.append(n)
                for k in sorted(quick_includes.get(n, [])):
                    if k not in visited:
                        q.append(k)
            for f in sorted(project_files):
                if f not in visited:
                    order.append(f)
            return order

        include_activity: dict[tuple[str, str], bool] = {}
        include_weights: Counter[tuple[str, str]] = Counter()
        external_includes: dict[str, set[str]] = defaultdict(set)
        final_graph: dict[str, set[str]] = {f: set() for f in project_files}

        # Iterative pass to achieve fixed-point with last-seen-wins semantics
        pass_no = 0
        while True:
            pass_no += 1
            if pass_no > self.max_passes:
                logger.warning(f"Reached max passes ({self.max_passes}); stopping iterative macro resolution.")
                break
            order = build_order()
            changed = False
            graph: dict[str, set[str]] = {f: set() for f in project_files}
            include_activity = {}
            include_weights = Counter()
            external_includes = defaultdict(set)

            for f in order:
                (
                    includes,
                    includes_with_activity,
                    counts,
                    found_defs,
                    found_undefs,
                ) = _scan_file_full(f, include_dirs_list, discovered_defines)
                _ = counts  # explicitly ignore unused variable

                # Apply undefs first (in the order they appeared)
                if found_undefs:
                    for name in found_undefs:
                        if name in discovered_defines:
                            del discovered_defines[name]
                            _ = define_sources.pop(name, None)
                            changed = True

                # Apply defines (override previous values)
                if found_defs:
                    for name, val in found_defs.items():
                        prev = discovered_defines.get(name, None)
                        if prev != val:
                            discovered_defines[name] = val
                            define_sources[name] = f
                            changed = True

                # Record includes (only resolves to project files if they were found under include_dirs)
                for (target, _), (_, active) in zip(includes, includes_with_activity):
                    if os.path.isabs(target) and os.path.exists(target):
                        if target in project_files_set:
                            # Avoid recording self-includes in DAG
                            if target != f:
                                graph[f].add(target)
                                include_activity[(f, target)] = active
                                include_weights[(f, target)] += 1
                        else:
                            external_includes[f].add(target)
                    else:
                        external_includes[f].add(target)

            # Check if stabilized
            if not changed:
                final_graph = graph
                break
            final_graph = graph

        return final_graph, include_activity, include_weights

    def _break_cycles(
        self,
        induced_graph: dict[str, set[str]],
        include_activity: dict[tuple[str, str], bool],
        include_weights: Counter[tuple[str, str]],
        graph: dict[str, set[str]],
    ) -> dict[str, set[str]]:
        """Break cycles in the dependency graph to create a DAG."""
        # Weights/activity for ranking edges
        prj_weights = {(u, v): int(include_weights.get((u, v), 1)) for u in graph for v in graph[u]}
        include_activity_map = {(u, v): bool(include_activity.get((u, v), True)) for u in graph for v in graph[u]}

        # Detect SCCs and break cycles
        sccs = _tarjan_scc(induced_graph)
        cyclic_sccs = [comp for comp in sccs if len(comp) > 1]

        dag = {n: set(deps) for n, deps in induced_graph.items()}
        removed_edges: list[tuple[str, str]] = []

        def remove_edge(u: str, v: str) -> None:
            if v in dag.get(u, ()):
                dag[u].remove(v)
                removed_edges.append((u, v))

        if cyclic_sccs:
            for comp in cyclic_sccs:
                comp_set = set(comp)
                comp_edges = [(u, v) for u in comp for v in dag[u] if v in comp_set]
                while True:
                    sub = {u: set(v for v in dag[u] if v in comp_set) for u in comp_set}
                    if all(len(c) == 1 for c in _tarjan_scc(sub)):
                        break

                    def rank_edge(e: tuple[str, str]):
                        u, v = e
                        active = include_activity_map.get((u, v), True)
                        inactive_rank = 0 if not active else 1  # prefer inactive edges (0)
                        weight = prj_weights.get((u, v), 1)
                        return (inactive_rank, weight, v, u)

                    cand = min(comp_edges, key=rank_edge)
                    remove_edge(*cand)
                    comp_edges = [(u, v) for u in comp for v in dag[u] if v in comp_set]

        return dag
