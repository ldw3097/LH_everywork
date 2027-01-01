use rusqlite::Connection;
use serde_json::{json, Value};
use std::cmp::Reverse;
const DASHES: &[char] = &['-', '‐', '‑', '‒', '–', '—', '−', '－'];
fn case_key(value: &str) -> String {
    value.replace(DASHES, "")
}

// Only literal pieces present in both standard names and case-number aliases
// can be required. Remaining predicates are checked against the original fields.
fn candidates(input: &str) -> String {
    let mut grams = vec![];
    for part in input.split_whitespace().flat_map(|word| word.split(DASHES)) {
        let chars: Vec<_> = part.chars().map(|c| c as u32).collect();
        if let [c] = chars.as_slice() {
            grams.push(format!("u{c:x}"));
        }
        for w in chars.windows(2) {
            grams.push(format!("b{:x}z{:x}", w[0], w[1]));
        }
    }
    grams.sort();
    grams.dedup();
    grams.truncate(32);
    grams.join(" ")
}

pub fn search(
    db: &Connection,
    value: &str,
    offset: usize,
    ids_only: bool,
) -> rusqlite::Result<Value> {
    let input = value.trim().to_lowercase();
    let terms: Vec<_> = input.split_whitespace().map(|t| (t, case_key(t))).collect();
    let key = lh_core::normalize(value);
    let case = case_key(&key);
    let query = candidates(&input);
    let sql = if query.is_empty() {
        "SELECT seq,fields FROM search_rows WHERE ?1=''"
    } else {
        "SELECT seq,fields FROM search_fts JOIN search_rows ON seq=search_fts.rowid WHERE search_fts MATCH ?1"
    };
    let mut stmt = db.prepare(sql)?;
    let mut rows = stmt.query([query])?;
    let mut hits = vec![];
    'next: while let Some(row) = rows.next()? {
        let fields = row
            .get_ref(1)?
            .as_str()
            .map_err(|_| rusqlite::Error::InvalidQuery)?;
        let mut parts = fields.split('\x1f');
        let (Some(names), Some(cases), Some(path), Some(body), Some(near)) = (
            parts.next(),
            parts.next(),
            parts.next(),
            parts.next(),
            parts.next(),
        ) else {
            continue;
        };
        let case_rank = if !case.is_empty() && cases.contains(&case) {
            if cases.split('\0').any(|n| n == case) {
                2
            } else {
                1
            }
        } else {
            0
        };
        let (mut title_terms, mut field_rank) = (0, 0);
        for &(term, ref alt) in &terms {
            let rank = if names.contains(term) {
                title_terms += 1;
                0
            } else if case_rank > 0 || (!alt.is_empty() && cases.contains(alt)) {
                1
            } else if path.contains(term) {
                2
            } else if body.contains(term) {
                3
            } else if near.contains(term) {
                4
            } else {
                continue 'next;
            };
            field_rank = field_rank.max(rank);
        }
        let name = names.split('\0').next().unwrap_or_default();
        let rank = if name == key {
            3
        } else if name.starts_with(&key) || names.split('\0').any(|n| n == key) {
            2
        } else if names.contains(&key) {
            1
        } else {
            0
        };
        hits.push((
            Reverse(rank),
            Reverse(title_terms),
            Reverse(case_rank),
            field_rank,
            row.get::<_, i64>(0)?,
        ));
    }
    hits.sort_unstable();
    let divider = hits.iter().position(|(_, Reverse(n), ..)| *n == 0);
    let mut results = vec![];
    let mut select = db.prepare(if ids_only {
        "SELECT id FROM search_rows WHERE seq=?"
    } else {
        "SELECT result FROM search_rows WHERE seq=?"
    })?;
    for hit in hits.iter().skip(offset).take(80) {
        let raw: String = select.query_row([hit.4], |r| r.get(0))?;
        results.push(if ids_only {
            Value::String(raw)
        } else {
            serde_json::from_str::<Value>(&raw).map_err(|_| rusqlite::Error::InvalidQuery)?
        });
    }
    Ok(json!({"items":results,"total":hits.len(),"divider":divider}))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn terms() {
        assert_eq!(candidates("보상"), "bbcf4zc0c1");
        assert_eq!(candidates("a-1"), "u31 u61");
        assert_eq!(case_key("1–2-3"), "123");
    }
}
