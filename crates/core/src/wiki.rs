//! Shared, deliberately narrow wiki grammar. The original text stays authoritative.
use serde_json::{json, Value};
type Result<T> = std::result::Result<T, &'static str>;

fn paragraph(s: &str, notes: &Value, prefix: &str) -> Result<Value> {
    let mut v = json!({});
    let (s, mut tail) = s.split_at(s.find("[^").unwrap_or(s.len()));
    let s = s.trim_end();
    if s.is_empty() || s.starts_with("# ") || s.starts_with("- ") || s.starts_with("```") {
        return Err("일반 문단을 입력하세요. 소제목은 ## 뒤에 적으세요.");
    }
    let mut refs = vec![];
    let mut extra = vec![];
    while !tail.is_empty() {
        let (key, rest) = tail
            .strip_prefix("[^")
            .and_then(|s| s.split_once(']'))
            .ok_or("각주 표시는 문단 끝에 모아 주세요.")?;
        let target = match notes[key]["type"].as_str() {
            Some("source") => &mut refs,
            Some("note") => &mut extra,
            _ => return Err("각주 정의가 없습니다. 하단의 각주 식별자를 확인하세요."),
        };
        target.push(format!("{prefix}{key}"));
        tail = rest.trim_start();
    }
    for (k, a) in [("ref", refs), ("note", extra)] {
        if !a.is_empty() {
            v[k] = if a.len() == 1 { json!(a[0]) } else { json!(a) }
        }
    }
    let mut parts = vec![];
    let mut text = String::new();
    let mut rest = s;
    while let Some((left, right)) = rest.split_once("](doc:") {
        let (before, label) = left
            .rsplit_once('[')
            .ok_or("문서 링크의 여는 괄호가 없습니다.")?;
        let (target, after) = right
            .split_once(')')
            .ok_or("문서 링크의 닫는 괄호가 없습니다.")?;
        if label.trim().is_empty()
            || label.contains(']')
            || target.is_empty()
            || !target
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b"_-".contains(&c))
        {
            return Err("문서 링크 형식은 [표시 이름](doc:문서ID)입니다.");
        }
        if !before.is_empty() {
            parts.push(json!(before))
        }
        parts.push(json!({"target":target,"label":label}));
        text.push_str(before);
        text.push_str(label);
        rest = after;
    }
    text.push_str(rest);
    if !parts.is_empty() {
        if !rest.is_empty() {
            parts.push(json!(rest))
        }
        v["inline"] = json!(parts)
    }
    v["text"] = json!(text);
    Ok(v)
}

// Return a cell model. Even validated markup never goes directly to innerHTML.
fn table(raw: &str) -> Result<Value> {
    let bad = "병합 표에는 table, tr, td, th 및 rowspan, colspan만 쓸 수 있습니다.";
    let mut rest = raw
        .strip_prefix("<table>")
        .and_then(|s| s.strip_suffix("</table>"))
        .ok_or(bad)?
        .trim();
    let mut rows = vec![];
    let mut merged = false;
    while !rest.is_empty() {
        let (mut row, after) = rest
            .strip_prefix("<tr>")
            .and_then(|s| s.split_once("</tr>"))
            .ok_or(bad)?;
        rest = after.trim();
        let mut cells = vec![];
        while !row.trim().is_empty() {
            let (head, content) = row
                .trim()
                .strip_prefix('<')
                .and_then(|s| s.split_once('>'))
                .ok_or(bad)?;
            let mut attrs = head.split_whitespace();
            let tag = attrs.next().ok_or(bad)?;
            if !matches!(tag, "th" | "td") {
                return Err(bad);
            }
            let (text, after) = content.split_once(&format!("</{tag}>")).ok_or(bad)?;
            if text.contains('<') {
                return Err(bad);
            }
            let mut cell = json!({"tag":tag,"text":text});
            for attr in attrs {
                let (k, v) = attr.split_once('=').ok_or(bad)?;
                if !matches!(k, "rowspan" | "colspan") || !cell[k].is_null() {
                    return Err(bad);
                }
                let n = v.trim_matches('"').parse::<u16>().map_err(|_| bad)?;
                if !(1..=100).contains(&n) {
                    return Err(bad);
                }
                merged |= n > 1;
                cell[k] = json!(n);
            }
            cells.push(cell);
            row = after;
        }
        if cells.is_empty() {
            return Err(bad);
        }
        rows.push(cells);
    }
    if !merged {
        return Err("셀 병합이 있는 표만 HTML로 작성할 수 있습니다.");
    }
    Ok(json!({"kind":"table","rows":rows}))
}

pub fn parse(body: &str, prefix: &str) -> Result<(Value, Value)> {
    if body.len() > 256 * 1024
        || body
            .chars()
            .any(|c| c.is_control() && !matches!(c, '\n' | '\t'))
    {
        return Err("본문 크기 또는 제어 문자를 확인하세요.");
    }
    let mut notes = json!({});
    let mut lines = body.lines().peekable();
    let mut content = vec![];
    for line in lines.by_ref() {
        if line.trim() == "## 각주" {
            break;
        }
        content.push(line)
    }
    for line in lines.filter(|l| !l.trim().is_empty()) {
        let (id, desc) = line
            .trim()
            .strip_prefix("[^")
            .and_then(|s| s.split_once("]: "))
            .ok_or("각주는 [^식별자]: 출처 — 내용 형식으로 적으세요.")?;
        let (ty, text) = desc
            .split_once(" — ")
            .ok_or("각주 유형 뒤에 — 기호가 필요합니다.")?;
        if id.is_empty()
            || !id.chars().all(|c| c.is_alphanumeric() || "._-".contains(c))
            || !notes[id].is_null()
            || text.trim().is_empty()
        {
            return Err("각주 식별자 중복 또는 빈 내용을 확인하세요.");
        }
        let ty = match ty {
            "출처" => "source",
            "설명" => "note",
            _ => return Err("각주 유형은 출처 또는 설명입니다."),
        };
        notes[id] = json!({"type":ty,"text":text});
    }
    let para = |s: &str| paragraph(s, &notes, prefix);
    let mut doc = Value::Null;
    let mut sections: Vec<Value> = vec![];
    let mut lead = vec![];
    let mut lines = content.into_iter().peekable();
    while let Some(line) = lines.next() {
        let s = line.trim();
        if s.is_empty() {
            continue;
        }
        if let Some(title) = s.strip_prefix("## ") {
            if doc.is_null() {
                return Err("첫 소제목 앞에 개요를 입력하세요.");
            }
            sections.push(json!({"title":title,"blocks":[]}));
            continue;
        }
        let block = if s == "```mermaid" || s.starts_with("<table>") {
            let chart = s == "```mermaid";
            let mut source = if chart { String::new() } else { s.to_string() };
            if chart || !s.ends_with("</table>") {
                loop {
                    let l = lines
                        .next()
                        .ok_or("차트 또는 표의 닫는 구분선이 없습니다.")?;
                    if chart && l.trim() == "```" {
                        break;
                    }
                    source.push('\n');
                    source.push_str(l);
                    if !chart && l.trim_end().ends_with("</table>") {
                        break;
                    }
                }
            }
            if chart {
                let lower = source.to_lowercase();
                if source.trim().is_empty()
                    || source.len() > 32000
                    || ["%%{", "//", "javascript:", "href", "<", "click "]
                        .iter()
                        .any(|k| lower.contains(k))
                    || lower
                        .lines()
                        .any(|l| l.trim() == "---" || l.split_whitespace().next() == Some("click"))
                {
                    return Err("차트에 외부 연결, HTML 또는 별도 설정을 넣을 수 없습니다.");
                }
                json!({"kind":"mermaid","text":source.trim()})
            } else {
                table(source.trim())?
            }
        } else if s == "-" && line.trim_start().starts_with("- ") {
            return Err("빈 목록 항목에 내용을 입력하거나 글머리기호를 지우세요.");
        } else if let Some(first) = s.strip_prefix("- ") {
            let mut items = vec![para(first)?];
            if line.starts_with("  ") {
                return Err("하위 항목 앞에 상위 항목을 입력하세요.");
            }
            while let Some(l) = lines.next_if(|l| l.trim_start().starts_with("- ")) {
                let text = l.trim_start()[2..].trim_end();
                if text.is_empty() {
                    return Err("빈 목록 항목에 내용을 입력하거나 글머리기호를 지우세요.");
                }
                let mut item = para(text)?;
                if l.starts_with("  ") {
                    item["nested"] = json!(true)
                }
                items.push(item)
            }
            json!({"kind":"list","items":items})
        } else {
            if s.starts_with('#') || s.starts_with("~~~") || s.starts_with("> ") {
                return Err("지원하지 않는 문단 형식입니다. 소제목은 ## 뒤에 적으세요.");
            }
            if s.starts_with('|')
                && s.ends_with('|')
                && lines
                    .peek()
                    .is_some_and(|l| l.contains("---") && l.contains('|'))
            {
                let mut rows = vec![];
                lines.next();
                for row in std::iter::once(line).chain(std::iter::from_fn(|| {
                    lines.next_if(|l| l.trim().starts_with('|'))
                })) {
                    let tag = if rows.is_empty() { "th" } else { "td" };
                    let cells = &row.trim()[1..];
                    rows.push(
                        cells
                            .strip_suffix('|')
                            .unwrap_or(cells)
                            .split('|')
                            .map(|text| json!({"tag":tag,"text":text.trim()}))
                            .collect::<Vec<_>>(),
                    )
                }
                json!({"kind":"table","rows":rows})
            } else {
                para(s)?
            }
        };
        if doc.is_null() {
            if block["text"].is_null() {
                return Err("첫 문단에는 개요를 적으세요.");
            }
            doc = block;
            doc["intro"] = doc.as_object_mut().unwrap().remove("text").unwrap();
        } else if let Some(section) = sections.last_mut() {
            section["blocks"].as_array_mut().unwrap().push(block)
        } else {
            lead.push(block)
        }
    }
    if doc.is_null() {
        return Err("본문을 입력하세요.");
    }
    if sections.iter().any(|s| s["blocks"] == json!([])) {
        return Err("소제목 아래에 본문을 입력하세요.");
    }
    doc["sections"] = json!(sections);
    if !lead.is_empty() {
        doc["lead"] = json!(lead)
    }
    Ok((doc, notes))
}

// A bounded line LCS produces replacement spans in base coordinates.
pub fn edits(a: &str, b: &str) -> String {
    let a: Vec<_> = a.split('\n').collect();
    let b: Vec<_> = b.split('\n').collect();
    let (n, m) = (a.len(), b.len());
    if (n + 1).saturating_mul(m + 1) > 2_000_000 {
        return json!([[0, n, b]]).to_string();
    }
    let mut l = vec![0u32; (n + 1) * (m + 1)];
    let at = |i: usize, j: usize| i * (m + 1) + j;
    for i in (0..n).rev() {
        for j in (0..m).rev() {
            l[at(i, j)] = if a[i] == b[j] {
                1 + l[at(i + 1, j + 1)]
            } else {
                l[at(i + 1, j)].max(l[at(i, j + 1)])
            }
        }
    }
    let (mut i, mut j) = (0, 0);
    let mut changes = vec![];
    while i < n || j < m {
        if i < n && j < m && a[i] == b[j] {
            i += 1;
            j += 1;
            continue;
        }
        let (x, y) = (i, j);
        while i < n || j < m {
            if i < n && j < m && a[i] == b[j] {
                break;
            }
            if j == m || (i < n && l[at(i + 1, j)] >= l[at(i, j + 1)]) {
                i += 1
            } else {
                j += 1
            }
        }
        changes.push(json!([x, i, &b[y..j]]));
    }
    json!(changes).to_string()
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn unfinished_list_and_empty_table_cells() {
        for last in ["- ", "  -    "] {
            assert!(parse(&format!("개요\n{last}"), "").is_err());
            assert!(parse(&format!("개요\n- 첫 항목\n{last}"), "").is_err());
        }
        let (doc, _) = parse("개요\n|가|나|\n|---|---|\n||내용|\n|내용||", "").unwrap();
        let rows = &doc["lead"][0]["rows"];
        assert_eq!(rows[1][0]["text"], "");
        assert_eq!(rows[1][1]["text"], "내용");
        assert_eq!(rows[2][1]["text"], "");
    }
    #[test]
    fn markup() {
        assert!(parse(
            "개요\n\n<table><tr><td colspan=\"2\">영역</td></tr></table>",
            ""
        )
        .is_ok());
        assert!(parse(
            "개요\n\n<table><tr><td onclick=evil>영역</td></tr></table>",
            ""
        )
        .is_err());
        assert!(parse("문장[^누락]", "").is_err());
        assert_eq!(edits("a\nb\nc", "a\nx\nc"), "[[1,2,[\"x\"]]]");
    }
}
