//! Content-stream interpreter: the text state that produces `Text(S, p)` (spec §5) and the
//! painting events the lint needs (spec §6).
//!
//! The interpreter runs over the decoded content streams of page `p` only (and the Form XObjects
//! they invoke, depth <= 4). Every text-showing operator becomes a [`TextEvent`] that records
//! where its string sits in the page text and the state needed to lint it (rendering matrix,
//! colours, clip, optional-content depth). Fills and images become [`PaintEvent`]s in content
//! order.

use crate::bail;
use crate::doc::{Page, Rect};
use crate::error::{Code, Error, Result};
use crate::fonts::Font;
use crate::lexer::{self, Lexer};
use crate::object::Object;
use crate::resolver::Reader;
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;

/// Word-break threshold in em: a horizontal gap of at least this much between the end of one
/// shown string and the start of the next is a space (spec §5 spacing rule). Frozen from the D1
/// measurement (`results/derived/c3-d1-word-gaps.md`): intra-word gaps <= 0.031 em, inter-word
/// gaps >= 0.249 em over 69,189 adjacent pairs in 300 documents; 0.14 is the valley midpoint.
pub const WORD_GAP_EM: f64 = 0.14;
/// Vertical displacement (em) beyond which a shown string starts a new line. The D1 measurement
/// shows same-line pairs at |perp| <= 0.02 em and line breaks at >= 1.1 em.
pub const LINE_GAP_EM: f64 = 0.3;
/// Form XObject nesting limit (spec §5: depth <= 4).
pub const MAX_FORM_DEPTH: u32 = 4;

const MAX_GS_DEPTH: usize = 32;
const MAX_OPERANDS: usize = 128;
const MAX_EVENTS: usize = 1_000_000;
const MAX_TEXT_BYTES: usize = 16 << 20;
const MAX_OPS: usize = 20_000_000;

/// A PDF matrix, row-vector convention: `[x' y' 1] = [x y 1] * M`.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Mat {
    pub a: f64,
    pub b: f64,
    pub c: f64,
    pub d: f64,
    pub e: f64,
    pub f: f64,
}

impl Mat {
    pub const IDENTITY: Mat = Mat { a: 1.0, b: 0.0, c: 0.0, d: 1.0, e: 0.0, f: 0.0 };

    pub fn new(a: f64, b: f64, c: f64, d: f64, e: f64, f: f64) -> Mat {
        Mat { a, b, c, d, e, f }
    }

    /// `self` applied first, then `next`.
    pub fn then(&self, n: &Mat) -> Mat {
        Mat {
            a: self.a * n.a + self.b * n.c,
            b: self.a * n.b + self.b * n.d,
            c: self.c * n.a + self.d * n.c,
            d: self.c * n.b + self.d * n.d,
            e: self.e * n.a + self.f * n.c + n.e,
            f: self.e * n.b + self.f * n.d + n.f,
        }
    }

    pub fn translate(tx: f64, ty: f64) -> Mat {
        Mat::new(1.0, 0.0, 0.0, 1.0, tx, ty)
    }

    pub fn apply(&self, x: f64, y: f64) -> (f64, f64) {
        (self.a * x + self.c * y + self.e, self.b * x + self.d * y + self.f)
    }

    /// Length of the transformed unit x vector.
    pub fn x_scale(&self) -> f64 {
        libm::sqrt(self.a * self.a + self.b * self.b)
    }

    /// Length of the transformed unit y vector.
    pub fn y_scale(&self) -> f64 {
        libm::sqrt(self.c * self.c + self.d * self.d)
    }

    /// Unit vector along the baseline direction.
    pub fn x_dir(&self) -> (f64, f64) {
        let l = self.x_scale();
        if l > 0.0 {
            (self.a / l, self.b / l)
        } else {
            (1.0, 0.0)
        }
    }

    /// Unit vector perpendicular to the baseline (the "up" direction).
    pub fn y_dir(&self) -> (f64, f64) {
        let l = self.y_scale();
        if l > 0.0 {
            (self.c / l, self.d / l)
        } else {
            (0.0, 1.0)
        }
    }

    pub fn is_finite(&self) -> bool {
        self.a.is_finite() && self.b.is_finite() && self.c.is_finite() && self.d.is_finite() && self.e.is_finite() && self.f.is_finite()
    }

    /// Axis-aligned bounding box of the image's unit square under `self`. An image XObject is
    /// painted into `[0,1] x [0,1]` and placed by the CTM; `/Width` and `/Height` are sample
    /// counts and must not scale the box (Q28).
    pub fn image_rect(&self) -> Rect {
        Rect::bbox(&[self.apply(0.0, 0.0), self.apply(1.0, 0.0), self.apply(1.0, 1.0), self.apply(0.0, 1.0)])
    }

    /// Axis-aligned bounding box of `r` under `self`.
    pub fn image_box(&self, r: &Rect) -> Rect {
        Rect::bbox(&[
            self.apply(r.x0, r.y0),
            self.apply(r.x1, r.y0),
            self.apply(r.x1, r.y1),
            self.apply(r.x0, r.y1),
        ])
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ColorSpace {
    DeviceGray,
    DeviceRgb,
    DeviceCmyk,
    Other,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Color {
    pub cs: ColorSpace,
    pub c: [f64; 4],
}

impl Color {
    pub const BLACK: Color = Color { cs: ColorSpace::DeviceGray, c: [0.0, 0.0, 0.0, 0.0] };

    /// V4: white in DeviceGray, DeviceRGB or DeviceCMYK.
    pub fn is_white(&self) -> bool {
        match self.cs {
            ColorSpace::DeviceGray => self.c[0] >= 1.0,
            ColorSpace::DeviceRgb => self.c[0] >= 1.0 && self.c[1] >= 1.0 && self.c[2] >= 1.0,
            ColorSpace::DeviceCmyk => self.c[0] <= 0.0 && self.c[1] <= 0.0 && self.c[2] <= 0.0 && self.c[3] <= 0.0,
            ColorSpace::Other => false,
        }
    }
}

/// One text-showing operator (`Tj`, `TJ` element, `'`, `"`).
#[derive(Debug, Clone)]
pub struct TextEvent {
    /// Content-order sequence number.
    pub seq: u32,
    /// Byte range of the event's string in `PageContent::text`.
    pub out_start: usize,
    pub out_end: usize,
    pub font: usize,
    /// Pen position at the start and at the end, user space.
    pub origin: (f64, f64),
    pub end: (f64, f64),
    /// User-space units per em along the baseline (font size x Tm x CTM x Th).
    pub em: f64,
    /// User-space units per em vertically.
    pub em_y: f64,
    pub x_dir: (f64, f64),
    pub y_dir: (f64, f64),
    pub render_mode: i64,
    pub fill: Color,
    pub stroke: Color,
    pub in_oc: bool,
    pub clip: Option<Rect>,
}

impl TextEvent {
    /// Bounding box of the shown string: the baseline segment from `origin` to `end`, extended
    /// from 0.25 em below to 0.75 em above.
    pub fn bbox(&self) -> Rect {
        let (ox, oy) = self.origin;
        let (ex, ey) = self.end;
        let (vx, vy) = self.y_dir;
        let lo = -0.25 * self.em_y;
        let hi = 0.75 * self.em_y;
        Rect::bbox(&[
            (ox + vx * lo, oy + vy * lo),
            (ex + vx * lo, ey + vy * lo),
            (ex + vx * hi, ey + vy * hi),
            (ox + vx * hi, oy + vy * hi),
        ])
    }
}

#[derive(Debug, Clone)]
pub enum PaintEvent {
    /// A path was painted. `rects` are the axis-aligned boxes of its `re` segments; `only_rects`
    /// is false when it also contains lines/curves or was only stroked.
    PathFill { seq: u32, rects: Vec<Rect>, only_rects: bool },
    Image { seq: u32, rect: Rect, masked: bool },
    Shading { seq: u32 },
}

/// What the geometric segmentation did between two adjacent shown strings.
#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
pub enum GapKind {
    /// No separator (below the word threshold).
    None,
    /// A word space.
    Space,
    /// A line break.
    Line,
}

/// One adjacent-pair measurement, in em units of the current text state.
#[derive(Debug, Clone, Copy, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct Gap {
    /// Displacement along the baseline / em.
    pub along_em: f64,
    /// Displacement perpendicular to the baseline / em.
    pub perp_em: f64,
    pub kind: GapKind,
    /// Previous pen end and this origin, in page user space (analysis only).
    pub prev_x: f64,
    pub prev_y: f64,
    pub next_x: f64,
    pub next_y: f64,
}

/// Upper bound on recorded gaps (native threshold analysis only).
pub const MAX_GAPS: usize = 4_000_000;

pub struct PageContent {
    pub text: String,
    pub events: Vec<TextEvent>,
    pub paints: Vec<PaintEvent>,
    /// Empty unless extraction was asked to record gaps ([`extract_page_text_with_gaps`]).
    pub gaps: Vec<Gap>,
}

impl PageContent {
    /// Events whose byte range intersects `[start, end)`.
    pub fn events_for(&self, start: usize, end: usize) -> impl Iterator<Item = &TextEvent> {
        self.events.iter().filter(move |e| e.out_start < end && start < e.out_end)
    }

    pub fn paints_after(&self, seq: u32) -> impl Iterator<Item = &PaintEvent> {
        self.paints.iter().filter(move |p| paint_seq(p) > seq)
    }

    pub fn paints_before(&self, seq: u32) -> usize {
        self.paints.iter().filter(|p| paint_seq(p) < seq).count()
    }
}

pub fn paint_seq(p: &PaintEvent) -> u32 {
    match p {
        PaintEvent::PathFill { seq, .. } | PaintEvent::Image { seq, .. } | PaintEvent::Shading { seq } => *seq,
    }
}

#[derive(Clone)]
struct Gs {
    ctm: Mat,
    fill: Color,
    stroke: Color,
    clip: Option<Rect>,
}

#[derive(Clone)]
struct Ts {
    font: Option<usize>,
    size: f64,
    char_spacing: f64,
    word_spacing: f64,
    h_scale: f64,
    leading: f64,
    rise: f64,
    render_mode: i64,
    line_mat: Mat,
    text_mat: Mat,
}

enum Seg {
    Rect(f64, f64, f64, f64),
    Other(f64, f64),
}

struct Interp<'a, 'r> {
    reader: &'a mut Reader<'r>,
    fonts: Vec<Font>,
    font_keys: Vec<Object>,
    text: String,
    events: Vec<TextEvent>,
    paints: Vec<PaintEvent>,
    seq: u32,
    gs: Gs,
    gs_stack: Vec<Gs>,
    ts: Ts,
    path: Vec<Seg>,
    pending_clip: bool,
    /// Marked-content stack: whether each open level is an `/OC` optional-content block.
    oc_stack: Vec<bool>,
    /// Pen position where the last shown string ended.
    last_end: Option<(f64, f64)>,
    /// A line break is due before the next shown string (new content stream / form).
    pending_break: bool,
    resources: Vec<Object>,
    form_depth: u32,
    ops: usize,
    gaps: Vec<Gap>,
    record_gaps: bool,
}

/// `Text(S, p)`: run page `p`'s content streams (spec §5).
pub fn extract_page_text(reader: &mut Reader<'_>, page: &Page) -> Result<PageContent> {
    extract(reader, page, false)
}

/// Like [`extract_page_text`], but records the adjacent-string gaps (threshold analysis only;
/// the guest does not record them).
pub fn extract_page_text_with_gaps(reader: &mut Reader<'_>, page: &Page) -> Result<PageContent> {
    extract(reader, page, true)
}

fn extract(reader: &mut Reader<'_>, page: &Page, record_gaps: bool) -> Result<PageContent> {
    // Decode every content stream first, then hand the reader to the interpreter.
    let mut streams: Vec<Vec<u8>> = Vec::with_capacity(page.contents.len());
    for &(n, g) in &page.contents {
        let obj = reader.get(n, g)?;
        let stream = match &obj {
            Object::Stream(s) => s.clone(),
            _ => bail!(Code::PageContentsMissing, "/Contents entry {n} {g} R of page {} is not a stream", page.index + 1),
        };
        streams.push(reader.stream_bytes(&stream)?);
    }
    // `/Resources` may be inherited as an indirect reference: resolve it before use.
    let mut resources: Vec<Object> = Vec::new();
    if let Some(r) = &page.resources {
        resources.push(reader.resolve(r)?);
    }
    let mut interp = make_interp(reader, resources, record_gaps);
    for (i, data) in streams.iter().enumerate() {
        interp.reset_stream(i > 0);
        interp.run(data)?;
    }
    Ok(PageContent { text: interp.text, events: interp.events, paints: interp.paints, gaps: interp.gaps })
}

fn make_interp<'a, 'r>(reader: &'a mut Reader<'r>, resources: Vec<Object>, record_gaps: bool) -> Interp<'a, 'r> {
    Interp {
        reader,
        fonts: Vec::new(),
        font_keys: Vec::new(),
        text: String::new(),
        events: Vec::new(),
        paints: Vec::new(),
        seq: 0,
        gs: default_gs(),
        gs_stack: Vec::new(),
        ts: default_ts(),
        path: Vec::new(),
        pending_clip: false,
        oc_stack: Vec::new(),
        last_end: None,
        pending_break: false,
        resources,
        form_depth: 0,
        ops: 0,
        gaps: Vec::new(),
        record_gaps,
    }
}

/// Text shown by the page's annotation appearance streams (`/AP /N`). Annotation text is NOT
/// part of `Text(S, p)` (spec §5: page content streams and the Form XObjects they invoke), but a
/// viewer paints it; the gate harness uses this to label such claims as out of scope.
pub fn extract_annotation_text(reader: &mut Reader<'_>, page: &Page) -> Result<String> {
    let mut out = String::new();
    let annots = page.annots.clone();
    let mut seen = 0usize;
    for a in &annots {
        let obj = reader.resolve(a)?;
        let Some(d) = obj.as_dict() else { continue };
        let Some(ap) = d.get_present("/AP") else { continue };
        let ap = reader.resolve(ap)?;
        let Some(apd) = ap.as_dict() else { continue };
        let Some(n) = apd.get_present("/N") else { continue };
        let n = reader.resolve(n)?;
        let mut appearance: Vec<Object> = Vec::new();
        match &n {
            Object::Stream(_) => appearance.push(n.clone()),
            Object::Dict(states) => {
                for (_, v) in states.entries() {
                    if let Ok(o) = reader.resolve(v) {
                        if matches!(o, Object::Stream(_)) {
                            appearance.push(o);
                        }
                    }
                }
            }
            _ => {}
        }
        for st in appearance {
            seen += 1;
            if seen > 256 {
                return Ok(out);
            }
            let Object::Stream(stream) = &st else { continue };
            let data = reader.stream_bytes(stream)?;
            let mut resources: Vec<Object> = Vec::new();
            if let Some(r) = stream.dict.get_present("/Resources") {
                resources.push(reader.resolve(r)?);
            } else if let Some(r) = &page.resources {
                resources.push(reader.resolve(r)?);
            }
            let mut interp = make_interp(reader, resources, false);
            interp.reset_stream(!out.is_empty());
            interp.run(&data)?;
            out.push_str(&interp.text);
        }
    }
    Ok(out)
}

fn default_gs() -> Gs {
    Gs { ctm: Mat::IDENTITY, fill: Color::BLACK, stroke: Color::BLACK, clip: None }
}

fn default_ts() -> Ts {
    Ts {
        font: None,
        size: 0.0,
        char_spacing: 0.0,
        word_spacing: 0.0,
        h_scale: 100.0,
        leading: 0.0,
        rise: 0.0,
        render_mode: 0,
        line_mat: Mat::IDENTITY,
        text_mat: Mat::IDENTITY,
    }
}

impl<'a, 'r> Interp<'a, 'r> {
    fn reset_stream(&mut self, later: bool) {
        self.gs = default_gs();
        self.gs_stack.clear();
        self.ts = default_ts();
        self.path.clear();
        self.pending_clip = false;
        self.oc_stack.clear();
        self.last_end = None;
        self.pending_break = later;
    }

    fn next_seq(&mut self) -> Result<u32> {
        self.seq += 1;
        if self.seq as usize > MAX_EVENTS {
            bail!(Code::LimitExceeded, "more than {MAX_EVENTS} text/paint events on the page");
        }
        Ok(self.seq)
    }

    fn run(&mut self, data: &[u8]) -> Result<()> {
        let mut lx = Lexer::new(data, 0);
        let mut operands: Vec<Object> = Vec::new();
        loop {
            lx.skip_ws();
            if lx.pos >= data.len() {
                return Ok(());
            }
            self.ops += 1;
            if self.ops > MAX_OPS {
                bail!(Code::LimitExceeded, "more than {MAX_OPS} content-stream tokens on the page");
            }
            let b = data[lx.pos];
            if lexer::is_regular(b) && !matches!(b, b'+' | b'-' | b'.' | b'0'..=b'9') {
                let start = lx.pos;
                while lx.pos < data.len() && lexer::is_regular(data[lx.pos]) {
                    lx.pos += 1;
                }
                let op = &data[start..lx.pos];
                self.operator(op, &operands, &mut lx, data)?;
                operands.clear();
                continue;
            }
            if b == b']' {
                bail!(Code::ContentStreamMalformed, "stray `]` at content offset {}", lx.pos);
            }
            let obj = lx.parse_object().map_err(|e| Error::new(Code::ContentStreamMalformed, format!("content offset {}: {}", lx.pos, e.detail)))?;
            if matches!(obj, Object::Stream(_)) {
                bail!(Code::ContentStreamMalformed, "stream in a content operand");
            }
            operands.push(obj);
            if operands.len() > MAX_OPERANDS {
                bail!(Code::LimitExceeded, "more than {MAX_OPERANDS} operands for one operator");
            }
        }
    }

    fn operator(&mut self, op: &[u8], ops: &[Object], lx: &mut Lexer<'_>, data: &[u8]) -> Result<()> {
        match op {
            // ---- graphics state ---------------------------------------------------------
            b"q" => {
                if self.gs_stack.len() >= MAX_GS_DEPTH {
                    bail!(Code::DepthExceeded, "more than {MAX_GS_DEPTH} nested `q`");
                }
                self.gs_stack.push(self.gs.clone());
            }
            b"Q" => {
                if let Some(gs) = self.gs_stack.pop() {
                    self.gs = gs;
                }
            }
            b"cm" => {
                let m = nums::<6>(op, ops)?;
                self.gs.ctm = Mat::new(m[0], m[1], m[2], m[3], m[4], m[5]).then(&self.gs.ctm);
                if !self.gs.ctm.is_finite() {
                    bail!(Code::ContentStreamMalformed, "`cm` produced a non-finite CTM");
                }
            }
            b"g" => self.gs.fill = Color { cs: ColorSpace::DeviceGray, c: [num(op, ops)?, 0.0, 0.0, 0.0] },
            b"G" => self.gs.stroke = Color { cs: ColorSpace::DeviceGray, c: [num(op, ops)?, 0.0, 0.0, 0.0] },
            b"rg" => {
                let v = nums::<3>(op, ops)?;
                self.gs.fill = Color { cs: ColorSpace::DeviceRgb, c: [v[0], v[1], v[2], 0.0] };
            }
            b"RG" => {
                let v = nums::<3>(op, ops)?;
                self.gs.stroke = Color { cs: ColorSpace::DeviceRgb, c: [v[0], v[1], v[2], 0.0] };
            }
            b"k" => {
                let v = nums::<4>(op, ops)?;
                self.gs.fill = Color { cs: ColorSpace::DeviceCmyk, c: v };
            }
            b"K" => {
                let v = nums::<4>(op, ops)?;
                self.gs.stroke = Color { cs: ColorSpace::DeviceCmyk, c: v };
            }
            b"cs" => {
                if let Some(n) = name(op, ops)? {
                    self.gs.fill.cs = named_cs(n);
                }
            }
            b"CS" => {
                if let Some(n) = name(op, ops)? {
                    self.gs.stroke.cs = named_cs(n);
                }
            }
            b"sc" | b"scn" => set_components(&mut self.gs.fill, ops),
            b"SC" | b"SCN" => set_components(&mut self.gs.stroke, ops),
            // ---- paths --------------------------------------------------------------------
            b"m" | b"l" => {
                let v = nums::<2>(op, ops)?;
                self.path.push(Seg::Other(v[0], v[1]));
            }
            b"v" | b"y" => {
                let v = nums::<4>(op, ops)?;
                self.path.push(Seg::Other(v[0], v[1]));
                self.path.push(Seg::Other(v[2], v[3]));
            }
            b"c" => {
                let v = nums::<6>(op, ops)?;
                self.path.push(Seg::Other(v[0], v[1]));
                self.path.push(Seg::Other(v[4], v[5]));
            }
            b"h" => {}
            b"re" => {
                let v = nums::<4>(op, ops)?;
                let (x, y, w, h) = (v[0], v[1], v[2], v[3]);
                self.path.push(Seg::Rect(x.min(x + w), y.min(y + h), x.max(x + w), y.max(y + h)));
            }
            b"S" | b"s" | b"f" | b"F" | b"f*" | b"B" | b"B*" | b"b" | b"b*" | b"n" => self.paint_path(op)?,
            b"W" | b"W*" => self.pending_clip = true,
            b"sh" => {
                let seq = self.next_seq()?;
                self.paints.push(PaintEvent::Shading { seq });
            }
            // ---- text -------------------------------------------------------------------------
            b"BT" => {
                self.ts.line_mat = Mat::IDENTITY;
                self.ts.text_mat = Mat::IDENTITY;
            }
            b"ET" => {}
            b"Tf" => {
                let n = name_at(op, ops, 1)?.ok_or_else(|| Error::new(Code::ContentStreamMalformed, "`Tf` without a font name"))?;
                let size = num(op, ops)?;
                self.ts.font = Some(self.font_index(n)?);
                self.ts.size = size;
            }
            b"Tj" => {
                let s = string(op, ops)?;
                self.show(s)?;
            }
            b"'" => {
                let s = string(op, ops)?;
                self.line_break_op()?;
                self.show(s)?;
            }
            b"\"" => {
                let aw = num_n(op, ops, 2)?;
                let ac = num_n(op, ops, 1)?;
                let s = string(op, ops)?;
                self.ts.word_spacing = aw;
                self.ts.char_spacing = ac;
                self.line_break_op()?;
                self.show(s)?;
            }
            b"TJ" => {
                let arr = match ops.last() {
                    Some(Object::Array(a)) => a.clone(),
                    _ => bail!(Code::ContentStreamMalformed, "`TJ` without an array operand"),
                };
                for item in &arr {
                    match item {
                        Object::String(s) => self.show(s)?,
                        Object::Int(v) => self.tj_adjust(*v as f64)?,
                        Object::Real(v) => self.tj_adjust(*v)?,
                        Object::Null => {}
                        _ => bail!(Code::ContentStreamMalformed, "`TJ` array has a non-string, non-number entry"),
                    }
                }
            }
            b"Tc" => self.ts.char_spacing = num(op, ops)?,
            b"Tw" => self.ts.word_spacing = num(op, ops)?,
            b"Tz" => self.ts.h_scale = num(op, ops)?,
            b"TL" => self.ts.leading = num(op, ops)?,
            b"Ts" => self.ts.rise = num(op, ops)?,
            b"Tr" => {
                let m = num(op, ops)?;
                self.ts.render_mode = if m.is_finite() { m as i64 } else { 0 };
            }
            b"Td" => {
                let v = nums::<2>(op, ops)?;
                self.move_line(v[0], v[1]);
            }
            b"TD" => {
                let v = nums::<2>(op, ops)?;
                self.ts.leading = -v[1];
                self.move_line(v[0], v[1]);
            }
            b"Tm" => {
                let m = nums::<6>(op, ops)?;
                let m = Mat::new(m[0], m[1], m[2], m[3], m[4], m[5]);
                if !m.is_finite() {
                    bail!(Code::ContentStreamMalformed, "`Tm` produced a non-finite matrix");
                }
                self.ts.text_mat = m;
                self.ts.line_mat = m;
            }
            b"T*" => self.line_break_op()?,
            // ---- XObjects, marked content, inline images -----------------------------------
            b"Do" => {
                if let Some(n) = name(op, ops)? {
                    self.do_xobject(n)?;
                }
            }
            b"BMC" => self.oc_stack.push(false),
            b"BDC" => {
                let inside = self.bdc_is_oc(ops)?;
                self.oc_stack.push(inside);
            }
            b"EMC" => {
                self.oc_stack.pop();
            }
            b"BI" => self.inline_image(lx, data)?,
            // Everything else (line styles, `gs`, text rendering parameters of Type3 fonts, ...) is
            // irrelevant to text: ignored.
            _ => {}
        }
        Ok(())
    }

    fn paint_path(&mut self, op: &[u8]) -> Result<()> {
        let ctm = self.gs.ctm;
        let mut rects = Vec::new();
        let mut only_rects = true;
        let mut all: Vec<(f64, f64)> = Vec::new();
        for seg in self.path.iter() {
            match seg {
                Seg::Rect(x0, y0, x1, y1) => {
                    let r = Rect::bbox(&[ctm.apply(*x0, *y0), ctm.apply(*x1, *y0), ctm.apply(*x1, *y1), ctm.apply(*x0, *y1)]);
                    all.extend_from_slice(&[(r.x0, r.y0), (r.x1, r.y1)]);
                    rects.push(r);
                }
                Seg::Other(x, y) => {
                    only_rects = false;
                    all.push(ctm.apply(*x, *y));
                }
            }
        }
        if self.pending_clip {
            let bbox = if all.is_empty() { Rect::new(0.0, 0.0, 0.0, 0.0) } else { Rect::bbox(&all) };
            self.gs.clip = Some(match self.gs.clip {
                Some(c) => c.intersection(&bbox),
                None => bbox,
            });
            self.pending_clip = false;
        }
        let stroked_only = matches!(op, b"S" | b"s");
        if !matches!(op, b"n") && !all.is_empty() {
            let seq = self.next_seq()?;
            self.paints.push(PaintEvent::PathFill { seq, rects, only_rects: only_rects && !stroked_only });
        }
        self.path.clear();
        Ok(())
    }

    /// `BDC`: whether the marked-content block is optional content (`/OC`).
    fn bdc_is_oc(&mut self, ops: &[Object]) -> Result<bool> {
        let props = match ops.last() {
            Some(Object::Dict(_)) | Some(Object::Ref(..)) | Some(Object::Stream(_)) => ops.last().unwrap().clone(),
            Some(Object::Name(n)) => match self.find_resource(b"Properties", n)? {
                Some(p) => p,
                None => return Ok(false),
            },
            _ => return Ok(false),
        };
        let props = self.reader.resolve(&props)?;
        let is_oc = match &props {
            Object::Dict(d) => d.get_present("/OC").is_some(),
            Object::Stream(s) => s.dict.get_present("/OC").is_some(),
            _ => false,
        };
        Ok(is_oc)
    }

    fn inline_image(&mut self, lx: &mut Lexer<'_>, data: &[u8]) -> Result<()> {
        // Key/value pairs up to `ID`, then the data, then `EI`. The run loop never sees these
        // tokens: the lexer position is moved past `EI` here.
        let mut dict = crate::object::Dict::new();
        loop {
            lx.skip_ws();
            if lx.consume_keyword(b"ID") {
                break;
            }
            let key = match lx.parse_object() {
                Ok(Object::Name(n)) => n,
                _ => bail!(Code::ContentStreamMalformed, "malformed inline-image dictionary at content offset {}", lx.pos),
            };
            let value = lx
                .parse_object()
                .map_err(|e| Error::new(Code::ContentStreamMalformed, format!("inline-image value at {}: {}", lx.pos, e.detail)))?;
            dict.push(key, value);
            if dict.entries().len() > 64 {
                bail!(Code::LimitExceeded, "inline-image dictionary with more than 64 entries");
            }
        }
        // Exactly one whitespace byte separates `ID` from the data.
        if data.get(lx.pos).is_some_and(|b| lexer::is_ws(*b)) {
            lx.pos += 1;
        }
        let start = lx.pos;
        let unterminated = || Error::new(Code::ContentStreamMalformed, "unterminated inline image");
        let end_by_len = image_len(&dict).filter(|len| start + len <= data.len());
        let end = match end_by_len {
            Some(len) if data[start + len..].starts_with(b"EI") => start + len,
            // Producers disagree on the data length; fall back to the delimiter scan.
            _ => find_ei(data, start).ok_or_else(unterminated)?,
        };
        let mut after = Lexer::new(data, end);
        after.skip_ws();
        if !after.consume_keyword(b"EI") {
            return Err(unterminated());
        }
        lx.pos = after.pos;
        let masked = dict.get_present("/SMask").is_some() || dict.get_present("/IM").is_some() || dict.get_present("/Mask").is_some();
        let rect = self.gs.ctm.image_rect();
        let seq = self.next_seq()?;
        self.paints.push(PaintEvent::Image { seq, rect, masked });
        Ok(())
    }

    fn do_xobject(&mut self, name: &[u8]) -> Result<()> {
        let Some(xo) = self.find_resource(b"XObject", name)? else { return Ok(()) };
        let obj = self.reader.resolve(&xo)?;
        let Object::Stream(st) = &obj else { return Ok(()) };
        match st.dict.get_name("/Subtype")? {
            Some(b"Image") => {
                let masked = st.dict.get_present("/SMask").is_some() || st.dict.get_present("/Mask").is_some();
                let rect = self.gs.ctm.image_rect();
                let seq = self.next_seq()?;
                self.paints.push(PaintEvent::Image { seq, rect, masked });
            }
            Some(b"Form") => {
                if self.form_depth >= MAX_FORM_DEPTH {
                    bail!(Code::DepthExceeded, "Form XObjects nested deeper than {MAX_FORM_DEPTH}");
                }
                let data = self.reader.stream_bytes(st)?;
                let m = match st.dict.get_array("/Matrix")? {
                    Some(a) if a.len() == 6 => {
                        let mut v = [0f64; 6];
                        for (i, x) in a.iter().enumerate() {
                            v[i] = x.as_f64().filter(|x| x.is_finite()).ok_or_else(|| Error::new(Code::ContentStreamMalformed, "Form /Matrix has a non-numeric entry"))?;
                        }
                        Mat::new(v[0], v[1], v[2], v[3], v[4], v[5])
                    }
                    _ => Mat::IDENTITY,
                };
                // A form runs in an implicit q..Q with its own resources and clips to its /BBox.
                let saved_gs = self.gs.clone();
                self.gs.ctm = m.then(&self.gs.ctm);
                if let Some(bb) = st.dict.get_array("/BBox")? {
                    if let Some(bb) = rect_from_array(bb) {
                        let bb = self.gs.ctm.image_box(&bb);
                        self.gs.clip = Some(match self.gs.clip {
                            Some(c) => c.intersection(&bb),
                            None => bb,
                        });
                    }
                }
                let pushed = match st.dict.get_present("/Resources") {
                    Some(r) => {
                        let r = self.reader.resolve(r)?;
                        self.resources.push(r);
                        true
                    }
                    None => false,
                };
                self.form_depth += 1;
                let (last_end, pending) = (self.last_end, self.pending_break);
                self.last_end = None;
                self.pending_break = true;
                let result = self.run(&data);
                self.form_depth -= 1;
                self.last_end = last_end;
                self.pending_break = pending;
                if pushed {
                    self.resources.pop();
                }
                self.gs = saved_gs;
                self.path.clear();
                result?;
            }
            _ => {}
        }
        Ok(())
    }

    fn move_line(&mut self, tx: f64, ty: f64) {
        self.ts.line_mat = Mat::translate(tx, ty).then(&self.ts.line_mat);
        self.ts.text_mat = self.ts.line_mat;
    }

    fn line_break_op(&mut self) -> Result<()> {
        self.move_line(0.0, -self.ts.leading);
        Ok(())
    }

    /// A `TJ` number: move the pen by `-v/1000` em along the baseline. Only the text matrix
    /// moves; the line matrix stays at the line start (PDF 9.4.4). The displacement is in
    /// thousandths of an em, so it is scaled by the font size and horizontal scaling.
    fn tj_adjust(&mut self, v: f64) -> Result<()> {
        let tx = -v / 1000.0 * self.ts.size * (self.ts.h_scale / 100.0);
        self.ts.text_mat = Mat::translate(tx, 0.0).then(&self.ts.text_mat);
        Ok(())
    }

    fn font_index(&mut self, name: &[u8]) -> Result<usize> {
        let entry = self
            .find_resource(b"Font", name)?
            .ok_or_else(|| Error::new(Code::FontMalformed, format!("`Tf` names font /{} that /Resources does not define", String::from_utf8_lossy(name))))?;
        if let Some(i) = self.font_keys.iter().position(|k| k == &entry) {
            return Ok(i);
        }
        let obj = self.reader.resolve(&entry)?;
        let font = Font::load(self.reader, obj)?;
        self.fonts.push(font);
        self.font_keys.push(entry);
        Ok(self.fonts.len() - 1)
    }

    fn find_resource(&mut self, category: &[u8], name: &[u8]) -> Result<Option<Object>> {
        for res in self.resources.iter().rev() {
            let Some(d) = res.as_dict() else { continue };
            if let Some(cat) = d.get_named_present(category) {
                let cat = self.reader.resolve(cat)?;
                if let Some(cd) = cat.as_dict() {
                    if let Some(v) = cd.get_named_present(name) {
                        return Ok(Some(v.clone()));
                    }
                }
            }
        }
        Ok(None)
    }

    fn show(&mut self, bytes: &[u8]) -> Result<()> {
        let Some(fi) = self.ts.font else { return Ok(()) };
        if self.fonts[fi].unmappable {
            bail!(Code::UnmappableText, "text is shown with a font that has no Unicode mapping");
        }
        let decoded = self.fonts[fi].decode_all(bytes);
        if decoded.is_empty() {
            return Ok(());
        }
        let tfs = self.ts.size;
        let th = self.ts.h_scale / 100.0;
        let text_to_user = self.ts.text_mat.then(&self.gs.ctm);
        let trm0 = Mat::new(tfs * th, 0.0, 0.0, tfs, 0.0, self.ts.rise).then(&text_to_user);
        let origin = trm0.apply(0.0, 0.0);
        let em = tfs * text_to_user.x_scale();
        if let Some(prev) = self.last_end {
            let (ux, uy) = text_to_user.x_dir();
            let (vx, vy) = text_to_user.y_dir();
            let (dx, dy) = (origin.0 - prev.0, origin.1 - prev.1);
            let along = dx * ux + dy * uy;
            let perp = dx * vx + dy * vy;
            let em_now = em;
            let kind = if perp.abs() > LINE_GAP_EM * em {
                self.push_newline();
                GapKind::Line
            } else if along >= WORD_GAP_EM * em {
                self.push_space();
                GapKind::Space
            } else {
                GapKind::None
            };
            if self.record_gaps {
                let (a, p) = if em_now > 0.0 { (along / em_now, perp / em_now) } else { (f64::NAN, f64::NAN) };
                if self.gaps.len() < MAX_GAPS {
                    self.gaps.push(Gap {
                        along_em: a,
                        perp_em: p,
                        kind,
                        prev_x: prev.0,
                        prev_y: prev.1,
                        next_x: origin.0,
                        next_y: origin.1,
                    });
                }
            }
        } else if self.pending_break {
            self.push_newline();
        }
        self.pending_break = false;
        let out_start = self.text.len();
        let mut advance = 0f64;
        let mut pieces: Vec<String> = Vec::with_capacity(decoded.len());
        {
            let font = &self.fonts[fi];
            for (code, s) in decoded {
                // Text-space displacement, in the units `Td`/`TD` use: the glyph width is in
                // 1/1000 em and is scaled by the font size (spec 9.4.4).
                let mut tx = font.width(code) / 1000.0 * tfs + self.ts.char_spacing;
                if font.is_space(code) {
                    tx += self.ts.word_spacing;
                }
                tx *= th;
                advance += tx;
                pieces.push(s);
            }
        }
        for s in &pieces {
            self.push_text(s);
        }
        let out_end = self.text.len();
        if out_end == out_start {
            return Ok(());
        }
        if out_end > MAX_TEXT_BYTES {
            bail!(Code::LimitExceeded, "more than {MAX_TEXT_BYTES} bytes of text on the page");
        }
        // Spec 9.4.4: `Tj`/`TJ` advance the text matrix by the total glyph displacement; the
        // line matrix stays at the line start so the next `Td`/`TD`/`T*` is relative to it.
        self.ts.text_mat = Mat::translate(advance, 0.0).then(&self.ts.text_mat);
        let trm1 = Mat::new(tfs * th, 0.0, 0.0, tfs, 0.0, self.ts.rise).then(&self.ts.text_mat).then(&self.gs.ctm);
        let end = trm1.apply(0.0, 0.0);
        let seq = self.next_seq()?;
        self.events.push(TextEvent {
            seq,
            out_start,
            out_end,
            font: fi,
            origin,
            end,
            em: trm0.x_scale(),
            em_y: trm0.y_scale(),
            x_dir: trm0.x_dir(),
            y_dir: trm0.y_dir(),
            render_mode: self.ts.render_mode,
            fill: self.gs.fill,
            stroke: self.gs.stroke,
            in_oc: self.oc_stack.iter().any(|&b| b),
            clip: self.gs.clip,
        });
        self.last_end = Some(end);
        Ok(())
    }

    fn push_space(&mut self) {
        if self.text.is_empty() || self.text.ends_with('\n') {
            return;
        }
        if !self.text.ends_with(' ') {
            self.text.push(' ');
        }
    }

    fn push_newline(&mut self) {
        while self.text.ends_with(' ') {
            self.text.pop();
        }
        if !self.text.is_empty() && !self.text.ends_with('\n') {
            self.text.push('\n');
        }
    }

    /// Append decoded text with whitespace normalisation (runs collapse, trailing spaces drop).
    fn push_text(&mut self, s: &str) {
        for ch in s.chars() {
            if ch == '\n' {
                self.push_newline();
            } else if ch.is_whitespace() {
                self.push_space();
            } else if !ch.is_control() {
                self.text.push(ch);
            }
        }
    }
}

fn nums<const N: usize>(op: &[u8], ops: &[Object]) -> Result<[f64; N]> {
    if ops.len() < N {
        bail!(Code::ContentStreamMalformed, "`{}` needs {} numeric operands", String::from_utf8_lossy(op), N);
    }
    let mut out = [0f64; N];
    for (i, o) in ops[ops.len() - N..].iter().enumerate() {
        out[i] = o.as_f64().filter(|v| v.is_finite()).ok_or_else(|| Error::new(Code::ContentStreamMalformed, format!("`{}` has a non-numeric operand", String::from_utf8_lossy(op))))?;
    }
    Ok(out)
}

fn num(op: &[u8], ops: &[Object]) -> Result<f64> {
    Ok(nums::<1>(op, ops)?[0])
}

fn num_n(op: &[u8], ops: &[Object], from_end: usize) -> Result<f64> {
    let n = ops.len().checked_sub(1 + from_end).ok_or_else(|| Error::new(Code::ContentStreamMalformed, format!("`{}` lacks operands", String::from_utf8_lossy(op))))?;
    ops[n].as_f64().filter(|v| v.is_finite()).ok_or_else(|| Error::new(Code::ContentStreamMalformed, format!("`{}` has a non-numeric operand", String::from_utf8_lossy(op))))
}

fn string<'s>(op: &[u8], ops: &'s [Object]) -> Result<&'s [u8]> {
    match ops.last() {
        Some(Object::String(s)) => Ok(s),
        _ => bail!(Code::ContentStreamMalformed, "`{}` without a string operand", String::from_utf8_lossy(op)),
    }
}

fn name<'s>(op: &[u8], ops: &'s [Object]) -> Result<Option<&'s [u8]>> {
    match ops.last() {
        Some(Object::Name(n)) => Ok(Some(n)),
        _ => bail!(Code::ContentStreamMalformed, "`{}` without a name operand", String::from_utf8_lossy(op)),
    }
}

/// The name operand `from_end` positions before the last gap (e.g. `Tf` has name, size).
fn name_at<'s>(op: &[u8], ops: &'s [Object], from_end: usize) -> Result<Option<&'s [u8]>> {
    match ops.len().checked_sub(1 + from_end).and_then(|i| ops.get(i)) {
        Some(Object::Name(n)) => Ok(Some(n)),
        _ => bail!(Code::ContentStreamMalformed, "`{}` without a name operand", String::from_utf8_lossy(op)),
    }
}

fn named_cs(n: &[u8]) -> ColorSpace {
    match n {
        b"DeviceGray" | b"G" | b"CalGray" => ColorSpace::DeviceGray,
        b"DeviceRGB" | b"RGB" | b"CalRGB" => ColorSpace::DeviceRgb,
        b"DeviceCMYK" | b"CMYK" => ColorSpace::DeviceCmyk,
        _ => ColorSpace::Other,
    }
}

fn set_components(color: &mut Color, ops: &[Object]) {
    let need = match color.cs {
        ColorSpace::DeviceGray => 1,
        ColorSpace::DeviceRgb => 3,
        ColorSpace::DeviceCmyk => 4,
        ColorSpace::Other => return,
    };
    let tail: Vec<f64> = ops.iter().rev().take(need).map(|o| o.as_f64().unwrap_or(f64::NAN)).collect();
    if tail.len() == need && tail.iter().all(|v| v.is_finite()) {
        for (i, v) in tail.iter().rev().enumerate() {
            color.c[i] = *v;
        }
    }
}

fn rect_from_array(a: &[Object]) -> Option<Rect> {
    if a.len() != 4 {
        return None;
    }
    let mut v = [0f64; 4];
    for (i, o) in a.iter().enumerate() {
        v[i] = o.as_f64().filter(|x| x.is_finite())?;
    }
    Some(Rect::new(v[0].min(v[2]), v[1].min(v[3]), v[0].max(v[2]), v[1].max(v[3])))
}

/// Data length of an unfiltered inline image, when it can be derived from its dictionary.
fn image_len(dict: &crate::object::Dict) -> Option<usize> {
    if dict.get_present("/Filter").is_some() {
        return None;
    }
    let w = dict.get_int("/Width").ok()?? as u64;
    let h = dict.get_int("/Height").ok()?? as u64;
    let bpc = dict.get_int("/BitsPerComponent").ok()?? as u64;
    let comps: u64 = match dict.get_present("/ColorSpace") {
        Some(Object::Name(n)) => match n.as_slice() {
            b"G" | b"DeviceGray" | b"CalGray" | b"Indexed" | b"I" => 1,
            b"RGB" | b"DeviceRGB" | b"CalRGB" | b"Lab" => 3,
            b"CMYK" | b"DeviceCMYK" => 4,
            _ => return None,
        },
        _ => return None,
    };
    if w == 0 || h == 0 || bpc == 0 || w > 1 << 20 || h > 1 << 20 {
        return None;
    }
    let row = (w * comps * bpc).div_ceil(8);
    usize::try_from(row.checked_mul(h)?).ok()
}

/// Find the `EI` that ends an inline image started at `from`: the first `EI` preceded by
/// whitespace and followed by whitespace, a delimiter or the end of the stream.
fn find_ei(data: &[u8], from: usize) -> Option<usize> {
    let mut p = from;
    while p + 2 <= data.len() {
        if data[p] == b'E' && data[p + 1] == b'I' && p > from && lexer::is_ws(data[p - 1]) {
            let after = data.get(p + 2).copied();
            if after.is_none_or(|b| !lexer::is_regular(b)) {
                return Some(p - 1);
            }
        }
        p += 1;
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Q28 regression: an image XObject occupies the unit square; the CTM places it, and
    /// `/Width` x `/Height` (sample counts) never scale it. This is the geometry V6 consumes.
    #[test]
    fn image_rect_is_the_ctm_placed_unit_square() {
        // p1_latex_full_i1_...: a 240x240 sample image, 42.52 pt per side, at (204.38, -68.34).
        let ctm = Mat::new(42.5197775, 0.0, 0.0, 42.5197775, 204.37931, -68.34195);
        let r = ctm.image_rect();
        let eps = 1e-9;
        assert!((r.x0 - 204.37931).abs() < eps);
        assert!((r.y0 - -68.34195).abs() < eps);
        assert!((r.x1 - 246.8990875).abs() < eps);
        assert!((r.y1 - -25.8221725).abs() < eps);
        // The old 240x240 scaling produced a ~10,204 pt box that covered the header at y≈783.
        assert!(!r.contains_point(300.0, 790.0));
    }

    #[test]
    fn image_rect_transforms_all_four_corners() {
        // 90-degree rotation: the unit square's box swaps its extents.
        let ctm = Mat::new(0.0, 42.5197775, -42.5197775, 0.0, 100.0, 200.0);
        let r = ctm.image_rect();
        let eps = 1e-9;
        assert!((r.x0 - (100.0 - 42.5197775)).abs() < eps);
        assert!((r.x1 - 100.0).abs() < eps);
        assert!((r.y0 - 200.0).abs() < eps);
        assert!((r.y1 - (200.0 + 42.5197775)).abs() < eps);
    }
}
