# Logo and Colors

Two Blocks, joined at their connector pins, spelling the letter b.

<div class="brand-sheet">
  <div class="on-dark"><img src="/brand/logo-dark.svg" alt="blocksd logo for dark backgrounds"></div>
  <div class="on-light"><img src="/brand/logo-light.svg" alt="blocksd logo for light backgrounds"></div>
</div>

## Downloads

| File                                                                                                                                   | Use it for                        |
| -------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------- |
| <a href="/blocksd/brand/logo-dark.svg" download>logo-dark.svg</a>, <a href="/blocksd/brand/logo-light.svg" download>logo-light.svg</a> | The name with the mark            |
| <a href="/blocksd/brand/mark.svg" download>mark.svg</a>, <a href="/blocksd/brand/mark-light.svg" download>mark-light.svg</a>           | The mark alone                    |
| <a href="/blocksd/brand/icon.svg" download>icon.svg</a>, <a href="/blocksd/brand/icon.png" download>icon.png</a>                       | App icons and avatars, 512 pixels |
| <a href="/blocksd/brand/repo-card.png" download>repo-card.png</a>                                                                      | Link previews, 1280 by 640 pixels |

The lettering is outlined, so no font is needed. Below 24 pixels, use the [favicon](/favicon.svg), which has a solid square in place of the pads.

## Colors

| Color  | On dark   | On light  |
| ------ | --------- | --------- |
| Cyan   | `#80ffea` | `#007f8e` |
| Purple | `#e135ff` | `#7e2bd5` |
| Base   | `#0a0812` | `#ffffff` |

The palette is [SilkCircuit](https://github.com/hyperb1iss/silkcircuit).

## Changing the Artwork

Every file is drawn by one script. Edit it and run it again:

```bash
just install-web
just brand
```

It needs `rsvg-convert`, which your package manager provides as librsvg.

<style>
.brand-sheet { display: grid; gap: 16px; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); margin: 24px 0; }
.brand-sheet div { display: grid; place-items: center; padding: 48px 32px; border: 1px solid var(--vp-c-divider); border-radius: 12px; }
.brand-sheet .on-dark { background: #0a0812; }
.brand-sheet .on-light { background: #fff; }
</style>
