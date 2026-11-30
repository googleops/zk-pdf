//! Document structure reached through the signed revision: catalog, page tree, one page.

use crate::bail;
use crate::error::{Code, Error, Result};
use crate::object::{Dict, Object};
use crate::resolver::{inherited, Reader};
use alloc::format;
use alloc::string::String;
use alloc::vec::Vec;

/// Page-tree depth limit.
pub const MAX_PAGE_TREE_DEPTH: u32 = 32;

/// Axis-aligned rectangle in user space, `x0 <= x1`, `y0 <= y1`.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Rect {
    pub x0: f64,
    pub y0: f64,
    pub x1: f64,
    pub y1: f64,
}

impl Rect {
    pub fn new(x0: f64, y0: f64, x1: f64, y1: f64) -> Rect {
        Rect { x0, y0, x1, y1 }
    }

    /// Bounding box of any number of points.
    pub fn bbox(points: &[(f64, f64)]) -> Rect {
        let mut r = Rect { x0: f64::INFINITY, y0: f64::INFINITY, x1: f64::NEG_INFINITY, y1: f64::NEG_INFINITY };
        for &(x, y) in points {
            r.x0 = r.x0.min(x);
            r.y0 = r.y0.min(y);
            r.x1 = r.x1.max(x);
            r.y1 = r.y1.max(y);
        }
        r
    }

    /// Proper (positive-area) intersection with `o`.
    pub fn overlaps(&self, o: &Rect) -> bool {
        self.x0 < o.x1 && o.x0 < self.x1 && self.y0 < o.y1 && o.y0 < self.y1
    }

    pub fn intersection(&self, o: &Rect) -> Rect {
        Rect::new(self.x0.max(o.x0), self.y0.max(o.y0), self.x1.min(o.x1), self.y1.min(o.y1))
    }

    pub fn is_empty(&self) -> bool {
        !(self.x0 < self.x1 && self.y0 < self.y1)
    }

    pub fn contains_point(&self, x: f64, y: f64) -> bool {
        x >= self.x0 && x <= self.x1 && y >= self.y0 && y <= self.y1
    }
}

/// Everything the claim and the lint need about page `index` (0-based).
pub struct Page {
    pub index: u32,
    /// Number of pages in the document (root `/Count`).
    pub page_count: u32,
    /// The page dictionary.
    pub dict: Dict,
    /// Effective (inherited, normalised) boxes.
    pub media_box: Rect,
    pub crop_box: Rect,
    /// `/Rotate` (inherited), 0/90/180/270.
    pub rotate: i64,
    /// Content streams in order.
    pub contents: Vec<(u32, u32)>,
    /// `/Resources` (inherited), if any.
    pub resources: Option<Object>,
    /// `/Annots` entries (references or direct dictionaries), in order.
    pub annots: Vec<Object>,
}

/// X2/X3 through the page tree, with `/Count` checks on every visited node.
pub fn load_page(reader: &mut Reader<'_>, index: u32) -> Result<Page> {
    let root = reader.xref.root()?;
    let catalog = reader.get_ref(root)?;
    let catalog = catalog
        .as_dict()
        .ok_or_else(|| Error::new(Code::CatalogMalformed, format!("the catalog (object {}) is not a dictionary", root.0)))?;
    let pages_ref = match catalog.get_present("/Pages") {
        Some(Object::Ref(n, g)) => (*n, *g),
        Some(_) => bail!(Code::PageTreeMalformed, "/Pages of the catalog is not an indirect reference"),
        None => bail!(Code::PageTreeMalformed, "the catalog has no /Pages"),
    };
    let pages = reader.get_ref(pages_ref)?;
    let pages = pages
        .as_dict()
        .ok_or_else(|| Error::new(Code::PageTreeMalformed, format!("the page tree root (object {}) is not a dictionary", pages_ref.0)))?
        .clone();
    match pages.get_name("/Type")? {
        None | Some(b"Pages") => {}
        Some(t) => bail!(Code::PageTreeMalformed, "the page tree root is /Type /{}", String::from_utf8_lossy(t)),
    }
    let page_count = node_count(&pages)?;
    if index >= page_count {
        bail!(Code::PageNotFound, "page {} does not exist (the document has {page_count} pages)", index + 1);
    }
    let page_dict = descend(reader, pages, index, 0)?;
    match page_dict.get_name("/Type")? {
        None | Some(b"Page") => {}
        Some(t) => bail!(Code::PageTreeMalformed, "page {} is /Type /{}", index + 1, String::from_utf8_lossy(t)),
    }

    let media = inherited(reader, &page_dict, "/MediaBox", MAX_PAGE_TREE_DEPTH)?
        .ok_or_else(|| Error::new(Code::PageTreeMalformed, format!("page {} has no /MediaBox", index + 1)))?;
    let media_box = parse_box(reader, &media)?;
    let crop_box = match inherited(reader, &page_dict, "/CropBox", MAX_PAGE_TREE_DEPTH)? {
        Some(c) => {
            let c = parse_box(reader, &c)?;
            let i = c.intersection(&media_box);
            if i.is_empty() {
                media_box
            } else {
                i
            }
        }
        None => media_box,
    };
    let rotate = match inherited(reader, &page_dict, "/Rotate", MAX_PAGE_TREE_DEPTH)? {
        Some(r) => match reader.resolve(&r)? {
            Object::Int(r) => r.rem_euclid(360),
            _ => bail!(Code::PageTreeMalformed, "/Rotate of page {} is not an integer", index + 1),
        },
        None => 0,
    };
    let resources = match inherited(reader, &page_dict, "/Resources", MAX_PAGE_TREE_DEPTH)? {
        Some(r) => Some(reader.resolve(&r)?),
        None => None,
    };
    if let Some(r) = &resources {
        if r.as_dict().is_none() {
            bail!(Code::PageResourcesMissing, "/Resources of page {} is not a dictionary", index + 1);
        }
    }
    let mut contents = Vec::new();
    match page_dict.get_present("/Contents") {
        None => {}
        Some(Object::Ref(n, g)) => contents.push((*n, *g)),
        Some(Object::Array(items)) => {
            for it in items {
                match it {
                    Object::Ref(n, g) => contents.push((*n, *g)),
                    Object::Null => {}
                    Object::Stream(_) => bail!(Code::ObjectMalformed, "a direct stream appears in /Contents of page {}", index + 1),
                    _ => bail!(Code::PageContentsMissing, "/Contents of page {} has an entry that is not a stream reference", index + 1),
                }
            }
        }
        Some(_) => bail!(Code::PageContentsMissing, "/Contents of page {} is neither a stream nor an array", index + 1),
    }
    let annots = match page_dict.get_array("/Annots")? {
        Some(a) => a.to_vec(),
        None => Vec::new(),
    };
    Ok(Page {
        index,
        page_count,
        dict: page_dict,
        media_box,
        crop_box,
        rotate,
        contents,
        resources,
        annots,
    })
}

fn node_count(pages: &Dict) -> Result<u32> {
    match pages.get_present("/Count") {
        Some(Object::Int(c)) if *c >= 0 && *c <= u32::MAX as i64 => Ok(*c as u32),
        Some(_) => bail!(Code::PageTreeMalformed, "the page tree /Count is not a non-negative integer"),
        None => bail!(Code::PageTreeMalformed, "a page tree node has no /Count"),
    }
}

fn parse_box(reader: &mut Reader<'_>, v: &Object) -> Result<Rect> {
    let v = reader.resolve(v)?;
    let arr = v.as_array().filter(|a| a.len() == 4).ok_or_else(|| Error::new(Code::PageTreeMalformed, "a page box is not an array of four numbers"))?;
    let mut n = [0f64; 4];
    for (i, o) in arr.iter().enumerate() {
        let o = reader.resolve(o)?;
        let x = o.as_f64().filter(|x| x.is_finite()).ok_or_else(|| Error::new(Code::PageTreeMalformed, "a page box has a non-numeric entry"))?;
        n[i] = x;
    }
    Ok(Rect::new(n[0].min(n[2]), n[1].min(n[3]), n[0].max(n[2]), n[1].max(n[3])))
}

/// Descend from a `/Pages` node to the `t`-th (0-based) leaf below it.
fn descend(reader: &mut Reader<'_>, node: Dict, mut t: u32, depth: u32) -> Result<Dict> {
    if depth > MAX_PAGE_TREE_DEPTH {
        bail!(Code::DepthExceeded, "page tree deeper than {MAX_PAGE_TREE_DEPTH}");
    }
    let kids = node
        .get_array("/Kids")?
        .ok_or_else(|| Error::new(Code::PageTreeMalformed, "a page tree node has no /Kids array"))?;
    if kids.is_empty() {
        bail!(Code::PageTreeMalformed, "a page tree node has an empty /Kids array");
    }
    // First pass: the node's /Count must equal the number of leaves below it (X2 page-index check).
    let mut sum: u64 = 0;
    let mut infos = Vec::with_capacity(kids.len());
    for kid in kids {
        let kd = reader.resolve(kid)?;
        let kd = match kd.as_dict() {
            Some(d) => d.clone(),
            None => bail!(Code::PageTreeMalformed, "a /Kids entry is not a dictionary"),
        };
        let ty = match kd.get_name("/Type")? {
            Some(t) => t.to_vec(),
            None => bail!(Code::PageTreeMalformed, "a /Kids entry has no /Type"),
        };
        let is_pages = ty == b"Pages";
        if !is_pages && ty != b"Page" {
            bail!(Code::PageTreeMalformed, "a /Kids entry is /Type /{}", String::from_utf8_lossy(&ty));
        }
        let count = if is_pages { node_count(&kd)? as u64 } else { 1 };
        sum += count;
        infos.push((kd, is_pages, count as u32));
    }
    let count = node_count(&node)? as u64;
    if sum != count {
        bail!(Code::PageTreeMalformed, "a page tree node declares /Count {count} but has {sum} pages below it");
    }
    for (kd, is_pages, count) in infos {
        if is_pages {
            if t < count {
                return descend(reader, kd, t, depth + 1);
            }
            t -= count;
        } else if t == 0 {
            return Ok(kd);
        } else {
            t -= 1;
        }
    }
    bail!(Code::PageTreeMalformed, "the page tree is inconsistent")
}
