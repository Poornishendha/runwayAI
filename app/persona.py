from enum import Enum


class Persona(str, Enum):
    SA        = "sa"
    PM        = "pm"
    VIBECODER = "vibecoder"


PERSONA_LABELS = {
    Persona.SA:        "Solutions Architect",
    Persona.PM:        "Product Manager",
    Persona.VIBECODER: "Vibecoder",
}

PERSONA_DESCRIPTIONS = {
    Persona.SA:        "Full technical detail — HCL diffs, resource ARNs, metric queries",
    Persona.PM:        "Business language — cost in $/mo, risk level, plain-English summaries",
    Persona.VIBECODER: "Guided flow — opinionated defaults, one-click actions, no jargon",
}


def persona_from_str(value: str) -> Persona:
    mapping = {p.value: p for p in Persona}
    return mapping.get(value.lower(), Persona.VIBECODER)
