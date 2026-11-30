//! Visibility lint (spec §6, rulings Q19/Q20): a conservative heuristic over the text-showing
//! operators that produced the match. `strict` rejects when any V1–V7 fires; `relaxed` only
//! reports the flags. Visibility is *not* proven — the spec says so explicitly.

use crate::content::{PaintEvent, PageContent, TextEvent};
use crate::doc::{Page, Rect};
use crate::error::Result;
use crate::resolver::Reader;
use alloc::vec::Vec;

/// `lint` policy (spec §2).
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum LintPolicy {
    Off,
    Strict,
    Relaxed,
}

/// V1: text render mode 3 (invisible) or 7 (clip only).
pub const V1_INVISIBLE_TEXT: u32 = 1 << 0;
/// V2: effective font size <= 0.5 pt, or a degenerate matrix.
pub const V2_TINY_TEXT: u32 = 1 << 1;
/// V3: the glyph origin lies outside the page's CropBox (or MediaBox).
pub const V3_OUTSIDE_PAGE: u32 = 1 << 2;
/// V4: white fill with no earlier painting on the page.
pub const V4_WHITE_FILL: u32 = 1 << 3;
/// V5: inside an `/OC` optional-content block.
pub const V5_OPTIONAL_CONTENT: u32 = 1 << 4;
/// V6: a later fill, image or covering annotation overlaps the text box.
pub const V6_COVERED_TEXT: u32 = 1 << 5;
/// V7: the active clipping path excludes the text box.
pub const V7_CLIPPED_TEXT: u32 = 1 << 6;
/// Relaxed-only: a later non-rectangular fill path overlaps the box.
pub const R_LATER_PATH: u32 = 1 << 7;
/// Relaxed-only: a later masked image overlaps the box.
pub const R_MASKED_IMAGE: u32 = 1 << 8;
/// Relaxed-only: an earlier white fill but also earlier painting (V4's conservative exception).
pub const R_PAINTED_BEFORE: u32 = 1 << 9;

/// Bits that reject under `lint = strict`.
pub const STRICT_BITS: u32 = V1_INVISIBLE_TEXT | V2_TINY_TEXT | V3_OUTSIDE_PAGE | V4_WHITE_FILL | V5_OPTIONAL_CONTENT | V6_COVERED_TEXT | V7_CLIPPED_TEXT;

/// Font sizes at or below this many points are "tiny" (V2).
pub const TINY_PT: f64 = 0.5;

/// Run the lint over the text events that produce `[start, end)` of the page text.
pub fn lint(reader: &mut Reader<'_>, page: &Page, content: &PageContent, start: usize, end: usize, policy: LintPolicy) -> Result<u32> {
    if policy == LintPolicy::Off {
        return Ok(0);
    }
    let mut flags = 0u32;
    let events: Vec<&TextEvent> = content.events_for(start, end).collect();
    // Covering annotations are resolved once per page.
    let mut annots: Option<Vec<(Rect, Vec<u8>)>> = None;
    for ev in &events {
        flags |= event_flags(ev, page, content);
        if annots.is_none() {
            annots = Some(resolve_annots(reader, page)?);
        }
        for (rect, subtype) in annots.as_ref().unwrap() {
            if covers(subtype) && rect.overlaps(&ev.bbox()) {
                flags |= V6_COVERED_TEXT;
            }
        }
        for paint in content.paints_after(ev.seq) {
            match paint {
                PaintEvent::PathFill { rects, only_rects, .. } => {
                    if *only_rects {
                        if rects.iter().any(|r| r.overlaps(&ev.bbox())) {
                            flags |= V6_COVERED_TEXT;
                        }
                    } else if rects.iter().any(|r| r.overlaps(&ev.bbox())) {
                        flags |= R_LATER_PATH;
                    }
                }
                PaintEvent::Image { rect, masked, .. } => {
                    if rect.overlaps(&ev.bbox()) {
                        flags |= if *masked { R_MASKED_IMAGE } else { V6_COVERED_TEXT };
                    }
                }
                PaintEvent::Shading { .. } => flags |= R_LATER_PATH,
            }
        }
    }
    if policy == LintPolicy::Strict && flags & STRICT_BITS != 0 {
        return Err(crate::error::Error::new(
            crate::error::Code::LintRejected,
            alloc::format!("visibility lint flags 0x{flags:03x}"),
        ));
    }
    Ok(flags)
}

fn event_flags(ev: &TextEvent, page: &Page, content: &PageContent) -> u32 {
    let mut flags = 0u32;
    // V1: invisible (3) or clip-only (7) render modes.
    if ev.render_mode == 3 || ev.render_mode == 7 {
        flags |= V1_INVISIBLE_TEXT;
    }
    // V2: <= 0.5 pt effective size, or a degenerate matrix.
    if !(ev.em > TINY_PT) || !(ev.em_y > TINY_PT) || !ev.em.is_finite() || !ev.em_y.is_finite() {
        flags |= V2_TINY_TEXT;
    }
    // V3: the glyph origin outside the crop box (or media box).
    let (ox, oy) = ev.origin;
    if !page.crop_box.contains_point(ox, oy) && !page.media_box.contains_point(ox, oy) {
        flags |= V3_OUTSIDE_PAGE;
    }
    // V4: white ink, with the conservative exception of earlier painting.
    let fill_modes = matches!(ev.render_mode, 0 | 2 | 4 | 6);
    let stroke_modes = matches!(ev.render_mode, 1 | 2 | 5 | 6);
    let white = (fill_modes && ev.fill.is_white()) || (stroke_modes && ev.stroke.is_white() && !fill_modes);
    if white {
        if content.paints_before(ev.seq) == 0 {
            flags |= V4_WHITE_FILL;
        } else {
            flags |= R_PAINTED_BEFORE;
        }
    }
    // V5: optional content.
    if ev.in_oc {
        flags |= V5_OPTIONAL_CONTENT;
    }
    // V7: an active clip that excludes the text box.
    if let Some(clip) = ev.clip {
        if !clip.overlaps(&ev.bbox()) {
            flags |= V7_CLIPPED_TEXT;
        }
    }
    flags
}

/// Ruling Q20: annotations that never hide text.
fn covers(subtype: &[u8]) -> bool {
    !matches!(subtype, b"Link" | b"Popup" | b"Highlight" | b"Underline" | b"StrikeOut" | b"Squiggly")
}

fn resolve_annots(reader: &mut Reader<'_>, page: &Page) -> Result<Vec<(Rect, Vec<u8>)>> {
    let mut out = Vec::new();
    for a in &page.annots {
        let obj = reader.resolve(a)?;
        let Some(d) = obj.as_dict() else { continue };
        let Some(subtype) = d.get_name("/Subtype")? else { continue };
        let rect = match d.get_array("/Rect")? {
            Some(r) if r.len() == 4 => {
                let mut v = [0f64; 4];
                let mut ok = true;
                for (i, x) in r.iter().enumerate() {
                    match x.as_f64().filter(|v| v.is_finite()) {
                        Some(val) => v[i] = val,
                        None => {
                            ok = false;
                            break;
                        }
                    }
                }
                if ok {
                    Some(Rect::new(v[0].min(v[2]), v[1].min(v[3]), v[0].max(v[2]), v[1].max(v[3])))
                } else {
                    None
                }
            }
            _ => None,
        };
        if let Some(rect) = rect {
            out.push((rect, subtype.to_vec()));
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::content::{Color, ColorSpace};
    use crate::doc::Page;
    use alloc::string::String;
    use alloc::vec;

    fn page() -> Page {
        Page {
            index: 0,
            page_count: 1,
            dict: crate::object::Dict::new(),
            media_box: Rect::new(0.0, 0.0, 612.0, 792.0),
            crop_box: Rect::new(0.0, 0.0, 612.0, 792.0),
            rotate: 0,
            contents: Vec::new(),
            resources: None,
            annots: Vec::new(),
        }
    }

    fn event(seq: u32, origin: (f64, f64)) -> TextEvent {
        TextEvent {
            seq,
            out_start: 0,
            out_end: 4,
            font: 0,
            origin,
            end: (origin.0 + 40.0, origin.1),
            em: 12.0,
            em_y: 12.0,
            x_dir: (1.0, 0.0),
            y_dir: (0.0, 1.0),
            render_mode: 0,
            fill: Color::BLACK,
            stroke: Color::BLACK,
            in_oc: false,
            clip: None,
        }
    }

    fn content(events: Vec<TextEvent>, paints: Vec<PaintEvent>) -> PageContent {
        PageContent { text: String::from("Text"), events, paints, gaps: Vec::new() }
    }

    #[test]
    fn clean_text_passes() {
        let c = content(vec![event(1, (100.0, 700.0))], Vec::new());
        let flags = event_flags(&c.events[0], &page(), &c);
        assert_eq!(flags, 0);
    }

    #[test]
    fn invisible_tiny_and_outside() {
        let mut ev = event(1, (100.0, 700.0));
        ev.render_mode = 3;
        assert_eq!(event_flags(&ev, &page(), &content(vec![ev.clone()], Vec::new())) & V1_INVISIBLE_TEXT, V1_INVISIBLE_TEXT);
        ev.render_mode = 0;
        ev.em = 0.4;
        ev.em_y = 0.4;
        assert_eq!(event_flags(&ev, &page(), &content(vec![ev.clone()], Vec::new())) & V2_TINY_TEXT, V2_TINY_TEXT);
        ev.em = 12.0;
        ev.em_y = 12.0;
        ev.origin = (700.0, 900.0);
        assert_eq!(event_flags(&ev, &page(), &content(vec![ev.clone()], Vec::new())) & V3_OUTSIDE_PAGE, V3_OUTSIDE_PAGE);
    }

    #[test]
    fn white_fill_without_earlier_paint() {
        let mut ev = event(1, (100.0, 700.0));
        ev.fill = Color { cs: ColorSpace::DeviceGray, c: [1.0, 0.0, 0.0, 0.0] };
        assert_eq!(event_flags(&ev, &page(), &content(vec![ev.clone()], Vec::new())) & V4_WHITE_FILL, V4_WHITE_FILL);
        let paints = vec![PaintEvent::Shading { seq: 1 }];
        let c = content(vec![TextEvent { seq: 2, ..ev.clone() }], paints);
        assert_eq!(event_flags(&c.events[0], &page(), &c) & V4_WHITE_FILL, 0);
        assert_eq!(event_flags(&c.events[0], &page(), &c) & R_PAINTED_BEFORE, R_PAINTED_BEFORE);
    }

    #[test]
    fn oc_clip_and_covering_paint() {
        let mut ev = event(1, (100.0, 700.0));
        ev.in_oc = true;
        ev.clip = Some(Rect::new(500.0, 500.0, 600.0, 600.0));
        let c = content(vec![ev.clone()], Vec::new());
        let flags = event_flags(&ev, &page(), &c);
        assert_eq!(flags & V5_OPTIONAL_CONTENT, V5_OPTIONAL_CONTENT);
        assert_eq!(flags & V7_CLIPPED_TEXT, V7_CLIPPED_TEXT);

        // A later filled rectangle over the text box.
        let cover = vec![PaintEvent::PathFill { seq: 2, rects: vec![Rect::new(90.0, 690.0, 200.0, 720.0)], only_rects: true }];
        let c = content(vec![event(1, (100.0, 700.0))], cover);
        let mut flags = 0;
        for p in c.paints_after(1) {
            if let PaintEvent::PathFill { rects, only_rects, .. } = p {
                assert!(*only_rects);
                if rects.iter().any(|r| r.overlaps(&c.events[0].bbox())) {
                    flags |= V6_COVERED_TEXT;
                }
            }
        }
        assert_eq!(flags & V6_COVERED_TEXT, V6_COVERED_TEXT);
        // The same rectangle *before* the text is not V6.
        let before = vec![PaintEvent::PathFill { seq: 0, rects: vec![Rect::new(90.0, 690.0, 200.0, 720.0)], only_rects: true }];
        let c = content(vec![event(1, (100.0, 700.0))], before);
        assert_eq!(c.paints_after(1).count(), 0);
        // Masked image: relaxed only.
        let img = vec![PaintEvent::Image { seq: 2, rect: Rect::new(90.0, 690.0, 200.0, 720.0), masked: true }];
        let c = content(vec![event(1, (100.0, 700.0))], img);
        let mut masked_seen = false;
        for p in c.paints_after(1) {
            if let PaintEvent::Image { masked, .. } = p {
                masked_seen = *masked;
            }
        }
        assert!(masked_seen);
    }

    #[test]
    fn coverage_geometry() {
        let ev_bbox = Rect::new(100.0, 697.0, 140.0, 709.0);
        assert!(Rect::new(90.0, 690.0, 200.0, 720.0).overlaps(&ev_bbox));
        assert!(!Rect::new(200.0, 690.0, 300.0, 720.0).overlaps(&ev_bbox));
        assert!(!Rect::new(100.0, 710.0, 140.0, 720.0).overlaps(&ev_bbox)); // touching, no area
    }
}
