"""What a player has to do now, and what the bot tells them: pure text functions, Dutch first and English in italics."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

EMPTY = {"", "TBD", "BYE"}
CLOSED = {"Complete", "Disqualified"}
PRE_START = {"", "Waiting for opponent", "Waiting for players", "Waiting for broadcast", "Ready to start"}
PROBLEMS = {
    "not a duel link": ("dit is geen link van een duel", "this is not a duel link"),
    "not a 1v1 duel": ("dit is geen 1-tegen-1-duel", "this is not a 1v1 duel"),
    "duel between other players": ("dit duel is niet door jullie twee gespeeld", "this duel was not played by the two of you"),
    "duel from before the tournament": ("dit duel is van vóór het toernooi", "this duel is from before the tournament"),
    "duel without a winner": ("dit duel heeft geen winnaar", "this duel has no winner"),
}


def both(dutch: str, english: str) -> str:
    return f"{dutch}\n*{english}*"


def _name(match: dict[str, Any], side: int) -> str:
    return str(match.get(f"player{side}") or "TBD")


def on_stream(match: dict[str, Any]) -> bool:
    return bool(match.get("highlighted")) and not match.get("admin_released")


def show_presets(match: dict[str, Any]) -> bool:
    """Right away, so a player can prepare the party; not when the organisers host it for the stream."""
    return not on_stream(match) and str(match.get("status")) not in CLOSED


def next_step(match: dict[str, Any]) -> str:
    you = match.get("you") if match.get("you") in (1, 2) else 0
    host, guest = _name(match, 1), _name(match, 2)
    ready = {1: bool(match.get("player1_ready")), 2: bool(match.get("player2_ready"))}
    if str(match.get("status")) in CLOSED:
        winner = str(match.get("winner") or "")
        score = str(match.get("series_score") or "")
        return both(f"Klaar! **{winner}** wint met {score}.", f"Done! {winner} wins {score}.") if winner else both("Deze wedstrijd is afgelopen.", "This match is closed.")
    if host in EMPTY or guest in EMPTY:
        return both("Je tegenstander is nog niet bekend. Je krijgt een DM zodra dat zo is.", "Your opponent is not known yet. You will get a DM as soon as they are.")
    if match.get("party_url"):
        if on_stream(match):
            return both("Open de party hieronder. Jullie spelen op stream, dus de organisatie verwerkt de uitslag.", "Open the party below. You are on stream, so the organisers handle the results.")
        return both(
            "Open de party hieronder en speel. Stuur **na elke game** de uitslag in, één speler is genoeg.",
            "Open the party below and play. Submit the result after every game; one of you is enough.",
        )
    if on_stream(match):
        return both(
            "📺 Jullie wedstrijd komt op stream. **De organisatie maakt de party** en laat weten wanneer jullie beginnen. Klik wel vast op Ready.",
            "Your match will be on stream. The organisers host the party and tell you when to start. Please click Ready already.",
        )
    if you and not ready[you]:
        return both("Klik op **Ready** als je er bent en kunt spelen.", "Click Ready when you are here and able to play.")
    if you and not ready[3 - you]:
        other = _name(match, 3 - you)
        return both(
            f"Wacht tot **{other}** op Ready klikt, je krijgt dan een DM. Reageert {other} niet? Meld het bij de organisatie.",
            f"Wait until {other} clicks Ready, you will get a DM. No response? Tell the organisers.",
        )
    if not (ready[1] and ready[2]):
        return both("Beide spelers klikken op **Ready**.", "Both players click Ready.")
    if you == 2:
        return both(
            f"**{host}** maakt de party. Je krijgt een DM met de link. Heeft {host} geen abonnement? Dan maak jij hem met de preset en stuur je de partylink in.",
            f"{host} hosts the party and you will get a DM with the link. No subscription? Then you host it with the preset and submit the party link.",
        )
    who, english = ("Maak", "Create") if you == 1 else (f"**{host}** maakt", f"{host} creates")
    send, english_send = ("stuur", "submit") if you == 1 else ("stuurt", "submits")
    return both(
        f"{who} de party met de **Game 1 preset** en {send} de partylink in. Geen abonnement? Dan doet **{guest}** dat.",
        f"{english} the party with the Game 1 preset and {english_send} the party link. No subscription? Then {guest} does.",
    )


def submission_text(match: dict[str, Any]) -> str:
    """The answer to a submitted result link; empty for an older sheet script that does not report it."""
    sent = match.get("submission")
    if not isinstance(sent, dict):
        return ""
    if sent.get("problem"):
        dutch, english = PROBLEMS.get(str(sent["problem"]), ("de organisatie moet hem nakijken", "the organisers have to check it"))
        return "⚠️ " + both(f"Deze link telt niet mee: {dutch}.", f"This link does not count: {english}.")
    status = str(sent.get("status") or "")
    if status == "Duplicate":
        return "ℹ️ " + both("Deze game was al ingestuurd, dat is in orde.", "This game was already submitted, all good.")
    if status.startswith("Confirmed"):
        score, winner, mode = str(match.get("series_score") or "0-0"), str(sent.get("winner") or ""), str(sent.get("mode") or "")
        if str(match.get("status")) == "Complete" and match.get("winner"):
            won = str(match["winner"])
            return "🏁 " + both(f"Verwerkt! **{won}** wint de wedstrijd met {score}.", f"Processed! {won} wins the match {score}.")
        game = f"**{winner}** wint {mode}" if winner else f"{mode} eindigt gelijk"
        english = f"{winner} wins {mode}" if winner else f"{mode} is a draw"
        # On stream the broadcast keeps the series score, so a submitted link does not change it.
        tail, english_tail = ("", "") if match.get("highlighted") else (f" De stand is {score}.", f" The score is {score}.")
        return "✅ " + both(f"Verwerkt! {game}.{tail}", f"Processed! {english}.{english_tail}")
    return "⏳ " + both(
        "Link ontvangen. De uitslag wordt binnen ongeveer 5 minuten automatisch verwerkt, je hoeft hem niet nog eens in te sturen.",
        "Link received. The result is processed automatically within about 5 minutes; no need to submit it again.",
    )


def _where() -> str:
    return "\n-# Typ `/mymatch` in de GeoNederland-server · Type `/mymatch` in the server"


def opponent_text(match: dict[str, Any], action: str) -> str:
    """The DM to the other player. `match` is seen from the player who clicked; empty when there is nothing to tell."""
    you = match.get("you")
    if you not in (1, 2):
        return ""
    me = _name(match, you)
    if action == "ready":
        seen = {**match, "you": 3 - you}
        if str(match.get("status")) not in PRE_START or match.get("party_url"):
            return ""
        return f"✅ **{me}** is Ready!\n{next_step(seen)}{_where()}"
    if action == "party":
        return "🎮 " + both(
            f"**{me}** heeft de party klaargezet: {match.get('party_url')}\nStuur na elke game de uitslag in, één speler is genoeg.",
            "The party is ready. Submit the result after every game; one of you is enough.",
        ) + _where()
    if action == "result" and str((match.get("submission") or {}).get("status") or "").startswith("Confirmed"):
        return submission_text(match) + _where()
    return ""


def _started(config: dict[str, Any], now: datetime) -> bool:
    text = str(config.get("Start At") or "").strip()
    try:
        start = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (start if start.tzinfo else start.replace(tzinfo=timezone.utc)) <= now


def opened_matches(
    known: set[str] | None, matches: list[dict[str, Any]], config: dict[str, Any], now: datetime
) -> tuple[list[dict[str, Any]], set[str]]:
    """Matches whose two players just became known. Nothing before the start, and nothing at the first poll after a
    restart: those players already got their message."""
    if not _started(config, now):
        return [], set()
    playable = [m for m in matches if _name(m, 1) not in EMPTY and _name(m, 2) not in EMPTY]
    keys = {f"{m.get('match_id')}|{_name(m, 1)}|{_name(m, 2)}" for m in playable}
    if known is None:
        return [], keys
    new = [
        m for m in playable
        if f"{m.get('match_id')}|{_name(m, 1)}|{_name(m, 2)}" not in known
        and str(m.get("status") or "") in PRE_START and not m.get("party_url")
    ]
    return new, known | keys


def opened_text(match: dict[str, Any], side: int) -> str:
    other = _name(match, 3 - side)
    head = both(
        f"Je wedstrijd staat klaar: **{match.get('round')}** tegen **{other}**, best of {match.get('best_of', 3)}.",
        f"Your match is open: {match.get('round')} against {other}, best of {match.get('best_of', 3)}.",
    )
    return f"🍀 {head}\n\n{next_step({**match, 'you': side})}{_where()}"
