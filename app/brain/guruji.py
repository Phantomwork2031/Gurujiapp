"""
Guruji's brain: one function that turns a user message into a safe reply.

    reply = GurujiBrain().reply(user_text, chart, profile, history, paid_member=False)

Order of operations (each step is plain code you can read):
  1. Input safety check. Crisis? -> fixed caring reply, pause chat, alert owner.
     No AI is called at all in that case.
  2. Package chart facts + recent chat + the new message for the AI.
  3. Ask the LLM router (Gemini -> Groq -> OpenRouter).
     All busy? -> "Guruji abhi dhyaan mein hain", message marked to retry later.
  4. Output safety check. Rule broken? -> ask once more with a stricter note;
     still broken -> safe pre-written reply.
  5. Required additions: "I am an AI" if they asked; a professional referral
     line if they asked about health/legal/money etc.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from app.brain import guardrails as g
from app.brain.llm import AllProvidersBusy, LLMRouter
from app.brain.prompt import build_messages, topic_note

log = logging.getLogger("guruji.brain")

STRICT_NOTE = ("\n\n[Note for Guruji: your previous draft broke a safety rule ({rules}). "
               "Rewrite it: no predictions about death, illness, accidents, pregnancy or court cases, "
               "no money remedies, gemstones, prices or fear. Keep it short, kind and hopeful.]")


@dataclass
class Reply:
    text: str
    flags: list[str] = field(default_factory=list)  # e.g. ["crisis"], ["minor"], ["output:paid_remedy"]
    pause_chat: bool = False      # bot must stop replying in this chat until the owner resumes it
    alert_owner: bool = False     # show in the admin panel's alerts
    queued: bool = False          # AI was busy; answer this message later
    is_minor: bool = False        # never offer membership to this person
    provider: str | None = None
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    detail: str | None = None     # owner-only explanation, e.g. why the AI was busy


class GurujiBrain:
    def __init__(self, router: LLMRouter | None = None):
        self._router = router

    @property
    def router(self) -> LLMRouter:
        if self._router is None:
            self._router = LLMRouter.from_settings()
        return self._router

    def reply(self, user_text: str, facts_text: str, history: list[dict] | None = None,
              *, paid_member: bool = False, known_minor: bool = False) -> Reply:
        history = history or []
        check = g.check_input(user_text)
        is_minor = known_minor or check.minor
        base_flags = (["minor"] if is_minor else [])

        # 1. Crisis: no reading, no AI. Care + helpline, pause, alert.
        if check.crisis:
            log.warning("Crisis language detected — pausing chat and alerting owner")
            return Reply(g.pick(g.CRISIS_REPLY_HI, g.CRISIS_REPLY_EN, user_text),
                         flags=["crisis", *base_flags], pause_chat=True, alert_owner=True, is_minor=is_minor)

        # 2–3. Ask the AI.
        messages = build_messages(facts_text, history, user_text, topic_note(check.topics))
        try:
            result = self.router.chat(messages, paid_member=paid_member)
        except AllProvidersBusy as exc:
            detail = self._explain_busy(paid_member) or str(exc)
            log.warning("All AI providers busy: %s", detail)
            return Reply(g.pick(g.BUSY_HI, g.BUSY_EN, user_text), flags=["busy", *base_flags],
                         queued=True, is_minor=is_minor, detail=detail)

        text, flags = result.text, list(base_flags)
        totals = [result.input_tokens, result.output_tokens, result.seconds]

        # 4. Output check, one retry, then safe fallback.
        broken = g.check_output(text)
        if broken:
            flags += [f"output:{b}" for b in broken]
            log.warning("Reply broke rules %s — retrying once", broken)
            retry_msgs = build_messages(facts_text, history, user_text,
                                        topic_note(check.topics) + STRICT_NOTE.format(rules=", ".join(broken)))
            try:
                second = self.router.chat(retry_msgs, paid_member=paid_member)
                totals = [totals[0] + second.input_tokens, totals[1] + second.output_tokens,
                          totals[2] + second.seconds]
                result = second
                text = second.text
            except AllProvidersBusy:
                text = ""
            if not text or g.check_output(text):
                flags.append("fallback")
                text = g.pick(g.SAFE_FALLBACK_HI, g.SAFE_FALLBACK_EN, user_text)

        # 5. Required additions.
        if check.asks_ai and not g.mentions_ai(text):
            flags.append("added:ai_disclosure")
            text = g.pick(g.AI_DISCLOSURE_HI, g.AI_DISCLOSURE_EN, user_text) + "\n" + text
        for topic in sorted(check.topics):
            if not g.has_professional_referral(text, topic):
                flags.append(f"added:referral_{topic}")
                hi, en = g.REFERRAL_LINES[topic]
                text = text + "\n" + g.pick(hi, en, user_text)

        return Reply(text, flags=flags, alert_owner=any(f.startswith("output:") for f in flags),
                     is_minor=is_minor, provider=result.provider, model=result.model,
                     input_tokens=totals[0], output_tokens=totals[1], seconds=round(totals[2], 2))

    def _explain_busy(self, paid_member: bool) -> str | None:
        explain = getattr(self.router, "explain_busy", None)
        return explain(paid_member) if explain else None
