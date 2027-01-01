"""Read one archived case note and its matching official Korean text.

The old note selects the relevant holding (particularly in multi-issue
judgments). Supplement it only from the same file and, for a court, the same
numbered holding. An order and the relief requested are different fields.
"""

import json
import re
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _plain(s):
    s = re.sub(r"\(www\.[a-z.]+\)+", "", s)
    s = re.sub(r"\[\^(?:판례|원문|부처)\]|https?://\S+|\u200b|<br\s*/?>", " ", s)
    s = " ".join(s.split()).replace("<", "〈").replace(">", "〉")
    s = re.sub(r"\*{2,}", lambda m: "＊" * len(m[0]), s)
    if s.startswith("“") and s.endswith("”"):
        s = s[1:-1].strip()
    return s


def _sentences(s):
    """Don't split dates, article numbers, quoted text or parenthesized notes."""
    start = 0
    depth = 0
    for m in re.finditer(r"[()「」“”]|(?<=[다음임함됨봄짐요])[.](?=\s|$)", s):
        if m[0] == ".":
            if not depth:
                yield s[start : m.end()].strip()
                start = m.end()
        else:
            depth = max(0, depth + (1 if m[0] in "(「“" else -1))
    if s[start:].strip():
        yield s[start:].strip()


def _official_section(path, court=False):
    if not path.is_file():
        return ""
    raw = path.read_text(encoding="utf-8")
    anchor = 'id="yo-' + path.stem + '">' if court else "3. 이유</strong>"
    body = raw.partition(anchor)[2]
    if court:
        body = body.partition("</h4>")[2].partition("</p>")[0]
    else:
        body = body.partition("</div>")[0]
    return _plain(unescape(re.sub(r"<[^>]+>", " ", body)))


def _words(s):
    return set(re.findall(r"[가-힣]{2,}", s))


def _reason(s, decision, question):
    """Choose one explicitly reasoned sentence, not a party's argument."""
    s = re.split(r"법령정비\s*권고|관계\s*법령>|<관계\s*법령|※", s)[0]
    anchors = _words(decision + " " + question)
    choices = []
    for part in _sentences(s):
        if not (36 <= len(part) <= 340 and part.endswith("다.")):
            continue
        if re.search(
            r"소수의견|반대의견|별개의견|주장|요청|이견|회신|감사드|[?]|[<>〈〉]", part
        ):
            continue
        if re.search(
            r"^(?:가\.|나\.|다\.|따라서|그러므로|그렇다면|이 사안은|이 사안의 쟁점)",
            part,
        ):
            continue
        if not re.search(
            r"때문|취지|따르면|따라서는|필요|고려|보아야|볼 수|의미|한정|해석|인정|어렵|으므로",
            part,
        ):
            continue
        matched = len(_words(part) & anchors)
        if matched < 2 or part in decision or decision in part:
            continue
        score = min(7, matched) + 3 * bool(re.search("때문|취지|으므로|의미", part))
        choices.append((score, part.removeprefix("○ ")))
    return max(choices, key=lambda x: x[0], default=(0, ""))[1]


def _question(s, subject):
    s = re.sub(r"^안녕하(?:십니까|세요)[.!?,\s]*", "", s)
    s = re.sub(r"\([^()]{0,30}＊+-＊+-＊+\)|감사합니다\.?$", "", s)
    s = re.split(r"※\s*(?:질의\s*배경|참고)|□\s*질의배경", s)[0].strip()
    # Long introductions often repeat the statute verbatim before the facts.
    if len(s) > 300:
        tail = re.split(r"규정하고 있는바,\s*|규정하고 있는 바,\s*", s)[-1]
        if len(tail) > 75 and "?" not in s[: -len(tail)]:
            s = tail
    return "" if s.rstrip("?. ") == subject.rstrip("?. ") else s


def _ministry(s):
    # Official letters include salutations, a paraphrase of the request,
    # contact details and sometimes a satisfaction survey.
    s = re.split(
        r"(?:(?:[34]\.|[＊*\-])\s*)?(?:귀하의 질문에 만족|답변\s*내용에 대한 추가|추가적인 설명이 필요|"
        r"이 답변은 법적|답변\s*내용\s*중 궁금|답변\s*내용이 만족|본 상담\(답변\)|"
        r"이와관련 보다 궁금한|※ 기타 설치 수량|기타, 상세한 내용은 첨부자료|"
        r"아울러,「산업입지의 개발에 관한 통합지침」은 법제처 국가법령정보센터|"
        r"조달청은 국가계약법령과 관련한 질의에 한하여|귀하의 질의에 만족|"
        r"더 궁금한 사항|이와 관련하여 궁금한 사항|더 궁금하신 사항|기타 궁금하신|"
        r"기타 문의사항|○ 답변이 도움이|6\. 본 사항은 구체적인 사실관계|※\s*위 답변)",
        s,
    )[0]
    s = re.sub(
        r"^.{0,420}?(?:검토\s*결과는 다음과 같습니다|(?:아래와|다음과) 같이 (?:답변\s*드립니다|답변해드리겠습니다|회신합니다)|"
        r"검토(?:한 )?의견은 다음과 같습니다|이에 대한 답변은 다음과 같습니다|\[답변\])[.]?\s*",
        "",
        s,
    )
    s = re.sub(r"^가\.\s*(?:먼저,|우선) 조달청은.{0,500}?나\.\s*", "", s)
    s = re.sub(r"^.{0,75}?(?:감사드립니다|대전지방국토관리청입니다)\.\s*", "", s)
    s = re.sub(
        r"(?<=다\.)\s*[^.]{0,140}(?:전화주시면|성심성의껏|☏|☎|＊＊-＊＊|친절하게).*",
        "",
        s,
    )
    s = re.sub(r"\((?:전화\s*)?＊+-＊+-＊+\)|, ＊+-＊+-＊+(?:, \d+)?", "", s)
    s = re.sub(r"(?<=다\.)(?=\S)", " ", s).rstrip("ㅇ ")
    if s.endswith("다,"):
        s = s[:-1] + "."
    s = re.sub(r"(?: 감사합니다[.]?| 끝[.]?)$", "", s.strip()).strip()
    s = re.sub(r"^[○ㅇ◦□◎●▶▷\-]\s*", "", s)
    if len(s) <= 350:
        return s
    # Preserve caveats with the response. For multi-part replies retain all
    # answers instead of silently choosing one for the entire question.
    if re.search(r"(?:질의|질문|회신)\s*(?:2|나)[. )번]|(?:^|\s)나\.\s*질의", s):
        return s
    parts = list(_sentences(s))
    for i, part in enumerate(parts):
        if i and re.match(
            r"^(?:[○ㅇ◦□◎●▶▷\-]\s*|[나다라]\.\s*)?(?:따라서(?! 위 답변| 아래 사항)|그러므로|이에 따라|귀 질의|귀하께서 질의)",
            part,
        ):
            return " ".join(parts[i:]).lstrip("○ㅇ◦□◎●▶▷- ")
    return s


def _court(s, source, locator, question):
    s = s.split("\n\n주문 원문 — ")[0].split("\n\n‘적극’은")[0]
    context = basis = ""
    if s.startswith("사실관계 — "):
        context, _, s = s.removeprefix("사실관계 — ").partition("\n\n판단 — ")
    elif s.startswith("쟁점은 「") and "」이다." in s:
        context, _, s = s.removeprefix("쟁점은 「").partition("」이다.")
        s = _plain(s).removeprefix("판결요지 발췌 — ")
    decision = _plain(s.removeprefix("판시사항 발췌 — "))
    if "판결요지" not in locator and "판결이유" not in locator:
        gist = _official_section(source, court=True)
        which = re.search(r"판시사항 (\[\d+\])", locator)
        if which:
            gist = re.split(r"\[\d+\]", gist.partition(which[1])[2])[0]
        elif re.search(r"\[\d+\]", gist):
            gist = ""
        basis = _reason(gist, decision, question + " " + context)
    return decision, _plain(context), basis


def extract_case(path: Path) -> dict:
    """Return plain strings for a single original int26, min26 or jur26 note."""
    head, body = (
        path.read_text(encoding="utf-8-sig").removeprefix("---\n").split("\n---\n", 1)
    )
    meta = {
        k: json.loads(v) for k, v in (row.split(":", 1) for row in head.splitlines())
    }
    title = meta["title"]
    kind = meta["group"].split("/")[0]
    source = ROOT / meta["source_file"]
    locator = next(iter(meta["evidence"].values()))["locator"]
    lead, *blocks = body.split("\n## ")
    intro = _plain(lead.strip().partition("\n\n")[2])
    sections = dict(part.strip().split("\n", 1) for part in blocks)
    citation = _plain(sections["각주"].split("출처 — ", 1)[1])
    context = basis = ""
    if kind == "판례":
        question, docket = title.rsplit(" · ", 1)
        authority, number = docket.split(" ", 1)
        stamp = re.search(r"(\d{4})\. *(\d{1,2})\. *(\d{1,2})\.", intro)
        date = "-".join(x.zfill(2) for x in stamp.groups()) if stamp else "일자 미표시"
        text = sections.get("쟁점과 판단") or sections["주요 쟁점과 판단"]
        decision, context, basis = _court(text.strip(), source, locator, question)
        if basis:
            citation = citation.rstrip(".") + "·판결요지."
    else:
        docket, date, _ = locator.rsplit(" · ", 2)
        if kind == "행정심판재결례":
            authority = intro.partition(" " + date + " 재결.")[0]
            number = docket.removeprefix(authority).strip()
            question = title.rsplit(" · " + docket, 1)[0]
            decision = _plain(sections.get("재결 주문") or sections["재결 결과"])
            basis = _plain(sections.get("판단 이유 중 발췌", ""))
        elif kind == "법령해석례":
            authority, number = docket.split(" ", 1)
            question = title.rsplit(" · " + docket, 1)[0]
            decision = _plain(
                sections.get("법제처 회답") or intro.partition("회답 — ")[2]
            )
            context = _question(_plain(sections["질의의 전제와 범위"]), question)
            basis = _reason(_official_section(source), decision, question)
            if basis:
                citation = citation.replace(
                    "회답·법령해석의 효력 등에 대한 안내.", "회답·이유."
                )
        elif kind == "중앙부처 1차 해석":
            authority = meta["group"].split("/")[1]
            number = (
                docket.removeprefix(authority).strip()
                or "자료번호 " + title.split()[-1]
            )
            question = citation.partition(docket + " · " + date + ", ")[2].rsplit(
                ", 자료번호 ", 1
            )[0]
            question = question or title.rsplit(" · ", 1)[0]
            reply = _plain(
                sections.get("부처 회답") or intro.partition("회답 발췌 — ")[2]
            )
            decision = _ministry(reply) or reply
            context = _question(
                _plain(
                    sections.get("질의의 전제와 범위")
                    or intro.partition("질의요지 — ")[2]
                ),
                question,
            )
            basis = _reason(_plain(sections.get("회신 이유", "")), decision, question)
        else:
            raise ValueError(f"Unsupported case type {kind} in {path}")
    return dict(
        kind=kind,
        number=number,
        authority=authority,
        date=date,
        question=question,
        decision=decision,
        context=context,
        basis=basis,
        citation=citation,
    )
