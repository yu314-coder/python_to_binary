"""Unordered containers whose key is found by a hash the program gives.

An unordered map is an ordered one here, which no program can tell while its
key has an order. A key with only `operator==` and a hash has none: `less`
compared where two of them stood. So where a program gives a hash - as an
argument of the container, or as `std::hash` of its own class - these are the
same tree ordered by what the hash answers, with the keys of one hash side by
side and told apart by equality, as C++ tells them apart.
"""

from __future__ import annotations

import re

_USED = re.compile(r"(?<![\w.>])unordered_(?:multi)?(map|set)\s*(<)")
_GIVEN_A_HASH = re.compile(r"\b(?:struct|class)\s+(?:std\s*::\s*)?hash\s*<")
_AN_ALIAS = re.compile(
    r"template<typename \w+(?:, typename \w+)?> using unordered_\w+ = \w+<\w+(?:, \w+)?>;\n"
)

#: Taken by value: a class it was never given for is then no number, and is
#: refused, where a reference is an address and would be hashed as one.
_HASHES = """
template<typename __T>
struct hash {
    size_t operator()(__T __v) const { return (size_t)__v; }
};
"""

_HASH_OF_TEXT = """
template<>
struct hash<string> {
    size_t operator()(const string &__v) const {
        size_t __h = 14695981039346656037UL;
        const char *__at = __v.data();
        for (size_t __i = 0; __i < __v.size(); ++__i) {
            __h = (__h ^ (unsigned char)__at[__i]) * 1099511628211UL;
        }
        return __h;
    }
};
"""

_ORDER = """
template<typename __K, typename __H, typename __E>
class __hash_order {
public:
    __H __hashes;
    __E __equals;
    __hash_order() { }
    int operator()(const __K &__a, const __K &__b) const {
        size_t __x = __hashes(__a);
        size_t __y = __hashes(__b);
        return __x < __y;
    }
    int __same(const __K &__a, const __K &__b) const { return __equals(__a, __b); }
};
"""


def hashed(text: str, F) -> str:
    """The text with containers of its own hashes, where it gives any."""

    if "unordered_" not in text:
        return text
    bare = F._without_literals(text)
    uses = [one.start() for one in _USED.finditer(bare)]
    given = _GIVEN_A_HASH.search(bare)
    if not uses or given is None and not any(
        _arguments(bare, one) > (2 if one.group(1) == "map" else 1)
        for one in _USED.finditer(bare)
    ):
        return text
    text = _given_for_copies(text, F)
    bare = F._without_literals(text)
    uses = [one.start() for one in _USED.finditer(bare)]
    first = min([
        *uses,
        *(one.start() for one in re.finditer(r"(?<![\w.>])(?:hash\s*<|__hash_given_\d)", bare)),
    ])
    from .cpp_more_library import _outside_everything

    at = _outside_everything(bare, first)
    written = [_HASHES]
    if re.search(r"\bclass\s+string\s*\{", bare):
        written.append(_HASH_OF_TEXT)
    written.append(_ORDER)
    for name in ("unordered_map", "unordered_multimap", "unordered_set", "unordered_multiset"):
        if re.search(rf"\b{name}\s*<", bare):
            written.append(_container(name, F))
    return (
        _AN_ALIAS.sub("", text[:at])
        + "namespace std {" + "".join(written) + "}\n"
        + text[at:]
    )


def _plainly(spelled: str) -> str:
    return re.sub(r"\bstd\s*::\s*|\s+", "", spelled)


def _angles_shut(bare: str, opened: int) -> int:
    """Where the `>` of the `<` at `opened` is, or -1."""

    depth = 0
    for index in range(opened, min(len(bare), opened + 2000)):
        depth += (bare[index] in "<([") - (bare[index] in ">)]")
        if depth == 0:
            return index
        if bare[index] in ";{}":
            break
    return -1


def _split(given: str) -> "list[str]":
    """Template arguments, apart at the commas outside every bracket."""

    depth, parts = 0, [""]
    for one in given:
        depth += (one in "<([") - (one in ">)]")
        if one == "," and depth == 0:
            parts.append("")
        else:
            parts[-1] += one
    return parts


def _given_for_copies(text: str, F) -> str:
    """`template<> struct hash<pair<int, int>>`, as a class of its own.

    The key is a copy of a template, spelled one way where the hash is given
    and another once the copy is written; so the hash has a name, and each
    container of that key is handed it.
    """

    names: "dict[str, str]" = {}
    head = re.compile(r"\btemplate\s*<\s*>\s*(?:struct|class)\s+((?:std\s*::\s*)?hash\s*(<))")
    bare = F._without_literals(text)
    for one in head.finditer(bare):
        shut = _angles_shut(bare, one.start(2))
        if shut > 0 and "<" in bare[one.end(): shut]:
            names.setdefault(_plainly(bare[one.end(): shut]), f"__hash_given_{len(names) + 1}")
    if not names:
        return text
    for one in reversed(list(re.finditer(
        r"(?<![\w.>])(\btemplate\s*<\s*>\s*(?:struct|class)\s+)?(?:std\s*::\s*)?hash\s*(<)", bare
    ))):
        shut = _angles_shut(bare, one.start(2))
        name = names.get(_plainly(bare[one.end(): shut])) if shut > 0 else None
        if name is None:
            continue
        made = f"struct {name}" if one.group(1) else ("std::" if "std" in one.group() else "") + name
        text = f"{text[:one.start()]}{made}{text[shut + 1:]}"
    bare = F._without_literals(text)
    for one in reversed(list(_USED.finditer(bare))):
        shut = _angles_shut(bare, one.start(2))
        if shut < 0:
            continue
        given = _split(bare[one.end(): shut])
        name = names.get(_plainly(given[0]))
        if name is not None and len(given) == (2 if one.group(1) == "map" else 1):
            text = f"{text[:shut]}, std::{name}{text[shut:]}"
    return text


def _arguments(bare: str, used: "re.Match[str]") -> int:
    shut = _angles_shut(bare, used.start(2))
    return len(_split(bare[used.end(): shut])) if shut > 0 else 0


def _replaced(text: str, was: str, now: str) -> str:
    if was not in text:
        raise AssertionError(f"the tree is not written with {was.strip()[:60]!r}")
    return text.replace(was, now, 1)


def _body_replaced(text: str, head: str, body: str) -> str:
    """The method that opens with `head`, given another body."""

    at = text.find(head)
    if at < 0:
        raise AssertionError(f"the tree has no {head.strip()!r}")
    depth, end = 0, at + len(head) - 1
    while True:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
        if depth == 0:
            return f"{text[:at]}{head}\n{body}    }}{text[end:]}"


def _container(name: str, F) -> str:
    mapped, multi = name.endswith("map"), "multi" in name
    key = "K" if mapped else "T"
    text = F._tree_container(name, mapped, multi)
    order = f"__hash_order<{key}, H, E>"
    text = _replaced(
        text, f"typename C = less<{key}> ", f"typename H = hash<{key}>, typename E = equal_to<{key}> "
    )
    text = re.sub(r"\bC __", f"{order} __", text)
    text = _replaced(text, "typedef C key_compare;", "typedef H hasher;\n    typedef E key_equal;")
    text = text.replace("const C &", f"const {order} &")
    text = _body_replaced(text, f"__tree_links *__lower(const {key} &__t_key) {{", """\
        __tree_links *__t_at = __end->__left;
        __tree_links *__t_found = __end;
        while (__t_at != 0) {
            if (!__comp(__key_of(__t_at), __t_key)) { __t_found = __t_at; __t_at = __t_at->__left; }
            else { __t_at = __t_at->__right; }
        }
        while (__t_found != __end) {
            if (__comp(__t_key, __key_of(__t_found))) { return __end; }
            if (__comp.__same(__key_of(__t_found), __t_key)) { return __t_found; }
            __t_found = __tree_next(__t_found);
        }
        return __end;
""")
    text = _body_replaced(text, f"__tree_links *__upper(const {key} &__t_key) {{", """\
        __tree_links *__t_at = __lower(__t_key);
        while (__t_at != __end) {
            if (!__comp.__same(__key_of(__t_at), __t_key)) { return __t_at; }
            __t_at = __tree_next(__t_at);
        }
        return __end;
""")
    # What is there already is found first: under one hash the way down goes
    # past every key, and says nothing of whether one of them is equal.
    opened = "        int __t_left = 1;\n        while (__t_at != 0) {\n            __t_parent = __t_at;\n"
    value = "__t_value.first" if mapped else "__t_value"
    stands = f"        __tree_links *__t_stands = __lower({value});\n        if (__t_stands != __end) {{\n"
    stands += (
        # Beside its equal, so that equal keys stay in a row.
        "            __t_at = 0;\n"
        "            __t_parent = __t_stands;\n"
        "            __t_left = 0;\n"
        "            if (__t_stands->__right != 0) { __t_parent = __tree_min(__t_stands->__right); __t_left = 1; }\n"
        if multi else
        "            *__t_fresh = 0;\n            return __t_stands;\n"
    ) + "        }\n"
    put = text.index("__tree_links *__put(")
    text = text[:put] + _replaced(
        text[put:], opened, opened.replace("        while", f"{stands}        while", 1)
    )
    if not multi:
        text = _replaced(
            text,
            f"                if (!__comp(__key_of(__t_at), {value})) {{\n"
            "                    *__t_fresh = 0;\n"
            "                    return __t_at;\n"
            "                }\n", "",
        )
    if mapped and not multi:
        at = text.index("V &operator[](")
        rest = _replaced(text[at:], opened, opened.replace(
            "        while",
            "        __tree_links *__t_stands = __lower(__t_key);\n"
            "        if (__t_stands != __end) { return ((pair<K, V> *)(__t_stands + 1))->second; }\n"
            "        while", 1,
        ))
        rest = _replaced(
            rest,
            "            else if (__comp(__key_of(__t_at), __t_key)) { __t_left = 0; __t_at = __t_at->__right; }\n"
            "            else { return ((pair<K, V> *)(__t_at + 1))->second; }\n",
            "            else { __t_left = 0; __t_at = __t_at->__right; }\n",
        )
        text = text[:at] + _replaced(rest, "map::at:  key not found", "unordered_map::at: key not found")
    return text
