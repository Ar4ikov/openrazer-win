//! egui drawn into a picture instead of a window.
//!
//! What `overlay.rs` puts on the screen has to be a picture with an alpha
//! channel, handed to Windows whole. This makes one from the same egui code a
//! page is drawn with, so a hint looks like the rest of Studio and can be
//! tested, and looked at, with no window at all. A hint is a few hundred pixels
//! a side and is drawn once, when what it says changes, so the triangles are
//! filled here rather than by a second OpenGL context.

use egui::epaint::{ClippedPrimitive, ImageData, ImageDelta, Mesh, Primitive, Vertex};
use egui::{vec2, Color32, FontDefinitions, FontFamily, Pos2, Rect, Vec2};
use openrazer_studio_core::theme;

/// A picture `width` x `height`, four bytes a pixel: red, green, blue, alpha,
/// with the colours already multiplied by the alpha.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Picture {
    pub width: usize,
    pub height: usize,
    pub rgba: Vec<u8>,
}

impl Picture {
    /// Write it to `path` as a PNG, to be looked at.
    pub fn save(&self, path: &std::path::Path) {
        let straight = self.rgba.chunks_exact(4).flat_map(|p| {
            let back = |v: u8| (u32::from(v) * 255 / u32::from(p[3].max(1))).min(255) as u8;
            [back(p[0]), back(p[1]), back(p[2]), p[3]]
        });
        if let Some(image) = image::RgbaImage::from_raw(self.width as u32, self.height as u32, straight.collect()) {
            let _ = image.save(path);
        }
    }
}

/// An egui with no window, and the glyphs it has drawn so far.
pub struct Canvas {
    ctx: egui::Context,
    atlas: Atlas,
}

#[derive(Default)]
struct Atlas {
    width: usize,
    height: usize,
    pixels: Vec<Color32>,
}

impl Canvas {
    /// A canvas that writes in `fonts`, those of Studio's own window.
    pub fn new(fonts: FontDefinitions) -> Canvas {
        let ctx = egui::Context::default();
        ctx.set_fonts(only_text(fonts));
        ctx.options_mut(|options| options.theme_preference = egui::ThemePreference::Dark);
        ctx.style_mut(|style| style.visuals.override_text_color = Some(theme::TEXT));
        Canvas { ctx, atlas: Atlas::default() }
    }

    /// `add` drawn on nothing, `size` points big at `scale` pixels a point.
    pub fn draw(&mut self, size: Vec2, scale: f32, mut add: impl FnMut(&mut egui::Ui)) -> Picture {
        let scale = scale.clamp(0.5, 8.0);
        let mut input = egui::RawInput { screen_rect: Some(Rect::from_min_size(Pos2::ZERO, size)), max_texture_side: Some(4096), ..Default::default() };
        input.viewports.entry(egui::ViewportId::ROOT).or_default().native_pixels_per_point = Some(scale);
        let output = self.ctx.run(input, |ctx| {
            egui::CentralPanel::default().frame(egui::Frame::NONE).show(ctx, &mut add);
        });
        for (_, delta) in &output.textures_delta.set {
            self.atlas.apply(delta);
        }
        let mut picture = Picture { width: (size.x * scale).round() as usize, height: (size.y * scale).round() as usize, rgba: Vec::new() };
        let mut pixels = vec![Color32::TRANSPARENT; picture.width * picture.height];
        for ClippedPrimitive { clip_rect, primitive } in self.ctx.tessellate(output.shapes, output.pixels_per_point) {
            if let Primitive::Mesh(mesh) = primitive {
                fill(&mut pixels, picture.width, picture.height, &mesh, clip_rect, output.pixels_per_point, &self.atlas);
            }
        }
        picture.rgba = pixels.iter().flat_map(|c| c.to_array()).collect();
        picture
    }
}

/// The fonts of Studio's window, where there is no window to ask.
pub fn studio_fonts() -> FontDefinitions {
    let ctx = egui::Context::default();
    theme::install_fonts(&ctx);
    let _ = ctx.run(egui::RawInput::default(), |_| {});
    ctx.fonts(|fonts| fonts.lock().fonts.definitions().clone())
}

/// `fonts` without the icon fonts and anything else a hint has no text in:
/// egui reads every font it is given, and keeps it.
fn only_text(mut fonts: FontDefinitions) -> FontDefinitions {
    let wanted = [FontFamily::Proportional, FontFamily::Name("bold".into()), FontFamily::Name("heavy".into())];
    fonts.families.retain(|family, _| wanted.contains(family));
    let proportional = fonts.families.get(&FontFamily::Proportional).cloned().unwrap_or_default();
    // egui's own styles name the monospace family, so it has to lead somewhere;
    // and a Studio started without its fonts installed still gets its text.
    for family in wanted.into_iter().chain([FontFamily::Monospace]) {
        fonts.families.entry(family).or_insert_with(|| proportional.clone());
    }
    let used: std::collections::BTreeSet<String> = fonts.families.values().flatten().cloned().collect();
    fonts.font_data.retain(|name, _| used.contains(name));
    fonts
}

impl Atlas {
    fn apply(&mut self, delta: &ImageDelta) {
        let [width, height] = delta.image.size();
        let pixels: Vec<Color32> = match &delta.image {
            ImageData::Font(image) => image.srgba_pixels(None).collect(),
            ImageData::Color(image) => image.pixels.clone(),
        };
        let Some([left, top]) = delta.pos else {
            *self = Atlas { width, height, pixels };
            return;
        };
        for (row, line) in pixels.chunks_exact(width.max(1)).enumerate().take(height) {
            let at = (top + row) * self.width + left;
            if let Some(into) = self.pixels.get_mut(at..at + width) {
                into.copy_from_slice(line);
            }
        }
    }

    /// The colour at `x`, `y` in texels, between the four around it as a
    /// graphics card does it.
    fn sample(&self, x: f32, y: f32) -> [f32; 4] {
        if self.pixels.is_empty() {
            return [1.0; 4];
        }
        let (x, y) = (x - 0.5, y - 0.5);
        let (left, top) = (x.floor(), y.floor());
        let (fx, fy) = (x - left, y - top);
        let at = |x: f32, y: f32| {
            let x = (x.max(0.0) as usize).min(self.width - 1);
            let y = (y.max(0.0) as usize).min(self.height - 1);
            self.pixels[y * self.width + x].to_array().map(|v| f32::from(v) / 255.0)
        };
        let corners = [at(left, top), at(left + 1.0, top), at(left, top + 1.0), at(left + 1.0, top + 1.0)];
        let weights = [(1.0 - fx) * (1.0 - fy), fx * (1.0 - fy), (1.0 - fx) * fy, fx * fy];
        std::array::from_fn(|i| corners.iter().zip(weights).map(|(c, w)| c[i] * w).sum())
    }
}

/// Parts of a pixel a corner of a triangle can be at: whole numbers, so that
/// two triangles that share an edge agree on which of them has each pixel.
const STEPS: f32 = 256.0;

fn fill(pixels: &mut [Color32], width: usize, height: usize, mesh: &Mesh, clip: Rect, scale: f32, atlas: &Atlas) {
    let left = (clip.min.x * scale).round().clamp(0.0, width as f32) as i64;
    let top = (clip.min.y * scale).round().clamp(0.0, height as f32) as i64;
    let right = (clip.max.x * scale).round().clamp(0.0, width as f32) as i64;
    let bottom = (clip.max.y * scale).round().clamp(0.0, height as f32) as i64;
    for corners in mesh.indices.chunks_exact(3) {
        let mut v: [&Vertex; 3] = std::array::from_fn(|i| &mesh.vertices[corners[i] as usize]);
        let point = |v: &Vertex| ((v.pos.x * scale * STEPS).round() as i64, (v.pos.y * scale * STEPS).round() as i64);
        let mut p = v.map(point);
        // Twice the area, signed: turned so that it is positive.
        let area = |p: &[(i64, i64); 3]| (p[1].0 - p[0].0) * (p[2].1 - p[0].1) - (p[1].1 - p[0].1) * (p[2].0 - p[0].0);
        let mut whole = area(&p);
        if whole == 0 {
            continue;
        }
        if whole < 0 {
            v.swap(1, 2);
            p.swap(1, 2);
            whole = -whole;
        }
        let steps = STEPS as i64;
        let first = |low: i64, limit: i64| (low.div_euclid(steps)).max(limit);
        let last = |high: i64, limit: i64| (high.div_euclid(steps) + 1).min(limit);
        let (x0, x1) = (first(p.iter().map(|p| p.0).min().unwrap_or(0), left), last(p.iter().map(|p| p.0).max().unwrap_or(0), right));
        let (y0, y1) = (first(p.iter().map(|p| p.1).min().unwrap_or(0), top), last(p.iter().map(|p| p.1).max().unwrap_or(0), bottom));
        // An edge belongs to the triangle on its right or below it, so that
        // no pixel on a shared edge is painted twice.
        let edge = |a: (i64, i64), b: (i64, i64), x: i64, y: i64| {
            let value = (b.0 - a.0) * (y - a.1) - (b.1 - a.1) * (x - a.0);
            let ours = b.1 < a.1 || (b.1 == a.1 && b.0 > a.0);
            (value, value > 0 || (value == 0 && ours))
        };
        for y in y0..y1 {
            for x in x0..x1 {
                let (cx, cy) = (x * steps + steps / 2, y * steps + steps / 2);
                let (a, in_a) = edge(p[1], p[2], cx, cy);
                let (b, in_b) = edge(p[2], p[0], cx, cy);
                let (c, in_c) = edge(p[0], p[1], cx, cy);
                if !(in_a && in_b && in_c) {
                    continue;
                }
                let weights = [a, b, c].map(|w| w as f32 / whole as f32);
                let mix = |of: &dyn Fn(&Vertex) -> f32| v.iter().zip(weights).map(|(v, w)| of(v) * w).sum::<f32>();
                let texel = atlas.sample(mix(&|v| v.uv.x) * atlas.width as f32, mix(&|v| v.uv.y) * atlas.height as f32);
                let source: [f32; 4] = std::array::from_fn(|i| mix(&|v| f32::from(v.color.to_array()[i])) * texel[i]);
                let under = &mut pixels[y as usize * width + x as usize];
                let keep = 1.0 - source[3] / 255.0;
                let [r, g, b, a] = std::array::from_fn(|i| (source[i] + f32::from(under.to_array()[i]) * keep).round().clamp(0.0, 255.0) as u8);
                *under = Color32::from_rgba_premultiplied(r, g, b, a);
            }
        }
    }
}

/// The size of a picture of `size` points with `margin` round it.
pub fn with_margin(size: Vec2, margin: f32) -> Vec2 {
    size + vec2(margin, margin) * 2.0
}

#[cfg(test)]
mod tests {
    use super::*;
    use egui::{pos2, CornerRadius, RichText};

    fn pixel(picture: &Picture, x: usize, y: usize) -> [u8; 4] {
        let at = (y * picture.width + x) * 4;
        picture.rgba[at..at + 4].try_into().unwrap()
    }

    #[test]
    fn a_rectangle_covers_its_own_pixels_and_no_others() {
        let mut canvas = Canvas::new(FontDefinitions::default());
        for scale in [1.0, 1.25, 2.0] {
            let picture = canvas.draw(vec2(40.0, 20.0), scale, |ui| {
                ui.painter().rect_filled(Rect::from_min_max(pos2(8.0, 4.0), pos2(32.0, 16.0)), CornerRadius::ZERO, Color32::from_rgb(200, 100, 50));
            });
            assert_eq!((picture.width, picture.height), ((40.0 * scale) as usize, (20.0 * scale) as usize));
            let at = |x: f32, y: f32| pixel(&picture, (x * scale) as usize, (y * scale) as usize);
            assert_eq!(at(20.0, 10.0), [200, 100, 50, 255], "the middle, where its two triangles meet, at {scale}");
            assert_eq!(at(2.0, 10.0), [0; 4]);
            assert_eq!(at(20.0, 18.0), [0; 4]);
        }
    }

    #[test]
    fn a_see_through_colour_is_laid_on_once() {
        let mut canvas = Canvas::new(FontDefinitions::default());
        let picture = canvas.draw(vec2(33.0, 21.0), 1.0, |ui| {
            ui.painter().rect_filled(Rect::from_min_max(pos2(0.0, 0.0), pos2(33.0, 21.0)), CornerRadius::ZERO, Color32::from_black_alpha(100));
        });
        // A seam along the diagonal would be darker than the rest.
        let inside: std::collections::BTreeSet<u8> = (2..19).flat_map(|y| (2..31).map(move |x| (x, y))).map(|(x, y)| pixel(&picture, x, y)[3]).collect();
        assert_eq!(inside.into_iter().collect::<Vec<_>>(), [100]);
    }

    #[test]
    fn text_is_written_and_written_again_after_the_scale_changes() {
        let mut canvas = Canvas::new(FontDefinitions::default());
        let ink = |picture: &Picture| picture.rgba.chunks_exact(4).filter(|p| p[3] > 128).count();
        let small = canvas.draw(vec2(120.0, 40.0), 1.0, |ui| {
            ui.label(RichText::new("1600 DPI").size(20.0));
        });
        let large = canvas.draw(vec2(120.0, 40.0), 2.0, |ui| {
            ui.label(RichText::new("1600 DPI").size(20.0));
        });
        assert!(ink(&small) > 100, "{}", ink(&small));
        assert!(ink(&large) > ink(&small) * 2, "{} and {}", ink(&small), ink(&large));
        let again = canvas.draw(vec2(120.0, 40.0), 1.0, |ui| {
            ui.label(RichText::new("3200 DPI").size(20.0));
        });
        assert!(ink(&again) > 100 && again != small);
    }

    #[test]
    fn colours_are_never_brighter_than_their_alpha() {
        let mut canvas = Canvas::new(FontDefinitions::default());
        let picture = canvas.draw(vec2(80.0, 40.0), 1.5, |ui| {
            ui.painter().rect_filled(Rect::from_min_max(pos2(6.0, 6.0), pos2(74.0, 34.0)), CornerRadius::same(8), Color32::from_rgb(68, 214, 44));
            ui.label("Basilisk V3");
        });
        assert!(picture.rgba.chunks_exact(4).all(|p| p[0].max(p[1]).max(p[2]) <= p[3]), "Windows takes colours multiplied by their alpha");
        assert_eq!(pixel(&picture, 0, 0), [0; 4]);
    }

    #[test]
    fn the_icon_fonts_are_left_out() {
        let mut fonts = FontDefinitions::default();
        fonts.font_data.insert("icons".into(), fonts.font_data.values().next().unwrap().clone());
        fonts.families.insert(FontFamily::Name("icons".into()), vec!["icons".into()]);
        let kept = only_text(fonts);
        assert!(!kept.font_data.contains_key("icons"));
        assert!(kept.families.contains_key(&FontFamily::Name("heavy".into())));
    }
}
