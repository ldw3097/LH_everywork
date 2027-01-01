use wasm_bindgen::prelude::*;

#[wasm_bindgen]
pub fn arrange(input: &[u32]) -> Result<Vec<f64>, JsError> {
    lh_core::layout(input).ok_or_else(|| JsError::new("Invalid tree layout"))
}

#[wasm_bindgen]
pub struct Titles(Vec<String>);

#[wasm_bindgen]
impl Titles {
    #[wasm_bindgen(constructor)]
    pub fn new(lines: &str) -> Self {
        Self(lines.lines().map(lh_core::normalize).collect())
    }
    pub fn find(&self, input: &str) -> Vec<u32> {
        let key = lh_core::normalize(input);
        if key.is_empty() {
            return vec![];
        }
        let mut groups = [vec![], vec![], vec![]];
        for (i, title) in self.0.iter().enumerate() {
            let rank = if title == &key {
                0
            } else if title.starts_with(&key) {
                1
            } else if title.contains(&key) {
                2
            } else {
                continue;
            };
            if groups[rank].len() < 80 {
                groups[rank].push(i as u32)
            }
        }
        groups.into_iter().flatten().take(80).collect()
    }
}
#[wasm_bindgen]
pub fn preview(body: &str) -> Result<String, JsError> {
    lh_core::wiki::parse(body, "")
        .map(|(d, n)| format!("[{d},{n}]"))
        .map_err(JsError::new)
}
#[wasm_bindgen]
pub fn edits(a: &str, b: &str) -> String {
    lh_core::wiki::edits(a, b)
}

#[cfg(feature = "offline")]
#[wasm_bindgen]
pub fn decompress_block(bytes: &[u8], size: usize) -> Result<Vec<u8>, JsError> {
    use std::io::Read;
    // This limit also applies to the uncompressed size declared by the packer.
    if size > 16 * 1024 * 1024 {
        return Err(JsError::new("Invalid offline block size"));
    }
    let reader = ruzstd::decoding::StreamingDecoder::new(bytes)
        .map_err(|error| JsError::new(&error.to_string()))?;
    let mut result = Vec::with_capacity(size);
    reader
        .take(size as u64 + 1)
        .read_to_end(&mut result)
        .map_err(|error| JsError::new(&error.to_string()))?;
    if result.len() != size {
        return Err(JsError::new("Incomplete offline block"));
    }
    Ok(result)
}
