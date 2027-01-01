//! Deterministic layout in preorder. No DOM or platform types cross this boundary.
pub fn layout(input: &[u32]) -> Option<Vec<f64>> {
    fn group(
        data: &[u32],
        pos: &mut usize,
        count: usize,
        depth: usize,
        dx: &mut Vec<f64>,
    ) -> Option<Vec<(f64, f64)>> {
        if depth > 256 || count > data.len() / 2 {
            return None;
        }
        let mut edges: Vec<(f64, f64)> = vec![];
        let mut indices = vec![];
        for _ in 0..count {
            let width = *data.get(*pos)? as f64;
            let children = *data.get(*pos + 1)? as usize;
            *pos += 2;
            let idx = dx.len();
            indices.push(idx);
            dx.push(0.);
            let mut outline = vec![(-width / 2., width / 2.)];
            if children > 0 {
                outline.extend(group(data, pos, children, depth + 1, dx)?);
            }
            let gap = if depth == 0 { 32. } else { 16. };
            let offset = edges
                .iter()
                .zip(&outline)
                .fold(0f64, |x, (a, b)| x.max(a.1 + gap - b.0));
            dx[idx] = offset;
            for (level, (left, right)) in outline.into_iter().enumerate() {
                if let Some(e) = edges.get_mut(level) {
                    e.1 = right + offset;
                } else {
                    edges.push((left + offset, right + offset));
                }
            }
        }
        let center = indices.last().map_or(0., |&idx| dx[idx] / 2.);
        for idx in indices {
            dx[idx] -= center;
        }
        for (l, r) in &mut edges {
            *l -= center;
            *r -= center;
        }
        Some(edges)
    }
    let mut dx = vec![];
    let mut pos = 1;
    let edges = group(input, &mut pos, *input.first()? as usize, 0, &mut dx)?;
    if pos != input.len() {
        return None;
    }
    for (l, r) in edges {
        dx.extend([l, r]);
    }
    Some(dx)
}

pub fn normalize(s: &str) -> String {
    s.to_lowercase()
        .chars()
        .filter(|c| !c.is_whitespace())
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn centered() {
        assert_eq!(
            layout(&[2, 88, 0, 88, 0]).unwrap(),
            [-60., 60., -104., 104.]
        );
    }
    #[test]
    fn depth_separation() {
        let x = layout(&[2, 88, 1, 196, 0, 88, 1, 196, 0]).unwrap();
        assert_eq!(&x[..4], &[-114., 0., 114., 0.]);
    }
    #[test]
    fn truncated() {
        assert!(layout(&[1, 88, 1]).is_none());
    }
    #[test]
    fn korean() {
        assert_eq!(normalize("  LH 매입 임대 "), "lh매입임대");
    }
}
pub mod wiki;
