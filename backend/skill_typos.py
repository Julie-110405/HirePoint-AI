"""Conservative spelling suggestions that never award skill credit."""
import re
from functools import lru_cache

from qualifications import evidence_for
from scoring import ALIASES, norm_skill


@lru_cache(maxsize=1)
def skill_vocabulary():
    from ai_service import COMMON_SKILLS
    return {norm_skill(skill) for skill in COMMON_SKILLS} | set(ALIASES.values()) | set(ALIASES)


@lru_cache(maxsize=2048)
def suggested_skill(raw):
    word = raw.casefold().strip()
    known = skill_vocabulary()
    if len(word) < 5 or not word.isascii() or not word.isalpha() or norm_skill(word) in known:
        return None
    def variants():
        for i, ch in enumerate(word):
            yield word[:i] + word[i + 1:]
            if i + 1 < len(word):
                yield word[:i] + word[i + 1] + ch + word[i + 2:]
        for i in range(len(word) + 1):
            for ch in "abcdefghijklmnopqrstuvwxyz":
                yield word[:i] + ch + word[i:]
                if i < len(word):
                    yield word[:i] + ch + word[i + 1:]
    matches = {variant for variant in variants() if len(variant) >= 5
               and variant in known and variant == norm_skill(variant)}
    return next(iter(matches)) if len(matches) == 1 else None


def job_suggestions(skills):
    return [{"typed": skill, "suggested": suggestion} for skill in skills
            if (suggestion := suggested_skill(skill))]


def resume_suggestions(missing, text):
    expected = {norm_skill(skill): skill for skill in missing}
    if not expected or not text:
        return []
    tokens = set(re.findall(r"(?<![\w+#])[a-zA-Z]{5,25}(?![\w+#])", text))
    found = {}
    for raw in sorted(tokens, key=str.casefold):
        if (match := suggested_skill(raw)) in expected and match not in found:
            excerpt, _ = evidence_for([raw], text)
            if excerpt:
                found[match] = {"typed": raw, "suggested": expected[match], "excerpt": excerpt}
    return list(found.values())
