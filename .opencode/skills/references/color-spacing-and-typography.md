# Color, Spacing, and Typography Reference

Use this as a starting point for a design system. Validate actual combinations and adapt to the product's identity. Example palettes are illustrative, not a substitute for contrast testing.

## 1. Color architecture

Define semantic roles before choosing exact values:

| Token role | Purpose |
|---|---|
| `background` | Overall page canvas |
| `surface` | Primary content surface |
| `surface-raised` | Dialogs, popovers, raised controls |
| `surface-subtle` | Quiet grouping and secondary regions |
| `text-primary` | Main content and headings |
| `text-secondary` | Supporting text with readable contrast |
| `text-muted` | Low-priority metadata; still readable |
| `border` | Structural separation |
| `border-strong` | Emphasis, focus-adjacent boundaries |
| `accent` | Brand and primary action |
| `accent-foreground` | Text/icon on accent surface |
| `focus` | Keyboard focus indicator |
| `success`, `warning`, `danger`, `info` | Semantic state roles |

Do not use a single “gray” for every role. Secondary text must remain readable, especially in dense tables and forms. Muted is not synonymous with nearly invisible.

## 2. Example palette directions

These are mood boards expressed as starter values. Adjust for contrast, brand, and display conditions.

### A. Warm editorial / craft-oriented product

| Role | Starter value |
|---|---|
| Canvas | `#F6F3ED` |
| Surface | `#FFFEFA` |
| Primary text | `#24231F` |
| Secondary text | `#625F57` |
| Border | `#DED9CF` |
| Accent | `#A0442F` |
| Accent foreground | `#FFFFFF` |
| Success | `#28634C` |
| Warning | `#8B5A17` |
| Danger | `#A33131` |

**Good fit:** editorial tools, creator products, thoughtful productivity, writing and research products. Use warm surfaces and a restrained earthy accent. Avoid turning every panel beige.

### B. Graphite / precision / technical tool

| Role | Starter value |
|---|---|
| Canvas | `#11151A` |
| Surface | `#191F26` |
| Raised surface | `#222A33` |
| Primary text | `#F1F4F7` |
| Secondary text | `#B4BEC9` |
| Border | `#35404B` |
| Accent | `#66A9F7` |
| Accent foreground | `#08182A` |
| Success | `#55C49A` |
| Warning | `#E7B45E` |
| Danger | `#F07878` |

**Good fit:** developer tools, monitoring, infrastructure, advanced admin products. Keep large surfaces quiet; use bright color for state and action, not as wallpaper.

### C. Forest / grounded / operations

| Role | Starter value |
|---|---|
| Canvas | `#F3F6F1` |
| Surface | `#FFFFFF` |
| Primary text | `#1D2A22` |
| Secondary text | `#526257` |
| Border | `#D7E0D7` |
| Accent | `#2E6B4E` |
| Accent foreground | `#FFFFFF` |
| Success | `#28734A` |
| Warning | `#93631B` |
| Danger | `#A33D3D` |

**Good fit:** sustainability, operations, field management, resource planning, health-adjacent non-clinical software. Avoid overusing leaf motifs and green status treatments.

### D. Clean neutral / product-led SaaS

| Role | Starter value |
|---|---|
| Canvas | `#F7F8FA` |
| Surface | `#FFFFFF` |
| Primary text | `#171B22` |
| Secondary text | `#596273` |
| Border | `#E0E4EA` |
| Accent | `#315FEA` |
| Accent foreground | `#FFFFFF` |
| Success | `#21845A` |
| Warning | `#986515` |
| Danger | `#C13F4A` |

**Good fit:** broad SaaS products where clarity and familiarity matter. Distinguish the product through composition, typography, and domain-specific interaction rather than adding a decorative gradient.

### E. High-contrast monochrome / information-first

| Role | Starter value |
|---|---|
| Canvas | `#FFFFFF` |
| Surface | `#FFFFFF` |
| Primary text | `#111111` |
| Secondary text | `#454545` |
| Border | `#B8B8B8` |
| Accent | `#111111` |
| Accent foreground | `#FFFFFF` |
| Success | `#176B3A` |
| Warning | `#7A4B00` |
| Danger | `#A21E2B` |

**Good fit:** documentation, dense data views, utilities, command-oriented tools. Use strong type hierarchy and selective accent, not a sea of heavy borders.

## 3. Contrast and color use

- Check text contrast against every actual surface, not just the main background.
- Normal-sized text should meet WCAG AA contrast (4.5:1); large text should meet 3:1. Non-text UI components and meaningful graphical boundaries generally need 3:1 against adjacent colors.
- Disabled controls still need to be understandable; do not use low contrast as the only sign of disabled state.
- Pair semantic color with text, icon, shape, or position.
- Focus must be visible against adjacent backgrounds.
- Check light and dark modes independently. Inverting colors mechanically rarely produces a good dark theme.

## 4. Spacing scale

A 4px base with 8px primary rhythm is a useful web starting point:

| Token | Example | Typical use |
|---|---:|---|
| `space-1` | 4px | icon/text micro-gap |
| `space-2` | 8px | compact related controls |
| `space-3` | 12px | label/control or compact list gap |
| `space-4` | 16px | standard component padding |
| `space-5` | 20px | moderate internal separation |
| `space-6` | 24px | form group / card section |
| `space-8` | 32px | page section separation |
| `space-10` | 40px | major grouping |
| `space-12` | 48px | large section gap |
| `space-16` | 64px | broad page rhythm |
| `space-20` | 80px | hero/major section spacing |

Do not apply the scale mechanically. A dense table needs compact rhythm; a landing page needs more breathing room. The important property is consistent relationships.

### Spacing relationship rules

- Label-to-field gap: small.
- Field-to-field gap within one group: moderate.
- Separate form groups: larger.
- Section heading-to-content: moderate.
- Unrelated page sections: large.
- Icon-to-label: small and consistent.
- Primary action-to-related secondary action: small, but visually distinct.

## 5. Typography scale

Example responsive roles:

| Role | Desktop starting range | Notes |
|---|---:|---|
| Display | 40–56px | Marketing hero only; keep line length short |
| H1 | 30–40px | One clear page title |
| H2 | 22–28px | Major section |
| H3 | 18–22px | Subsection |
| Body | 14–16px | 16px is a safe general default |
| Supporting | 13–14px | Use readable contrast |
| Metadata | 12–13px | Keep limited; do not put essential detail here |
| Code/data | 12–14px | Use tabular numbers where comparison matters |

Use a consistent typeface strategy. A single family with a good range may be sufficient. Pair display and body fonts only when the pairing adds identity without harming readability.

## 6. Line height and measure

- Body text: approximately 1.45–1.65 line height.
- Headings: approximately 1.1–1.25 depending on font and size.
- Long-form reading: target roughly 60–78 characters per line.
- Dense data: optimize alignment and scanability, not prose line length.

## 7. Corners, borders, and elevation

- Use a small number of radius tokens, such as 4, 8, 12, and 16px.
- Match radius to component scale and product character.
- Borders are useful for grouping and control boundaries; do not outline every nested wrapper.
- Use elevation to express layer and interaction, not to make everything float.
- Large, soft shadows are not a substitute for page hierarchy.

## 8. Tokens before one-off styling

Prefer semantic tokens such as `--surface`, `--text-secondary`, and `--space-4` over scattered raw values. Keep dark and light themes semantic: the role remains constant while the value changes. Audit the final rendered result, because tokens alone do not guarantee accessible contrast.
