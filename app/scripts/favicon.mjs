// public/favicon.ico (16, 32 and 48 px) and public/apple-touch-icon.png (180 px) drawn from public/icon.svg.
// Browsers and crawlers ask for /favicon.ico whatever the page links; iOS ignores SVG icons and wants an opaque
// 180 px PNG. The outputs are committed; run `npm run favicon` again after changing icon.svg.
import {readFileSync, writeFileSync} from 'node:fs';
import {dirname, join} from 'node:path';
import {fileURLToPath} from 'node:url';
import sharp from 'sharp';

const PUBLIC = join(dirname(fileURLToPath(import.meta.url)), '..', 'public');
const svg = readFileSync(join(PUBLIC, 'icon.svg'));
const PAPER = '#f5f2e4'; // the light theme colour (layout.tsx themeColor)

// The 26 x 32 mark, centred on a square canvas, `fill` of the square's height, on `bg` (transparent when null).
async function square(size, fill, bg = null) {
  const h = Math.round(size * fill);
  const mark = await sharp(svg, {density: 72 * Math.max(1, h / 32) * 2}).resize({height: h}).png().toBuffer();
  const {width: w} = await sharp(mark).metadata();
  return sharp({create: {width: size, height: size, channels: 4, background: bg ?? {r: 0, g: 0, b: 0, alpha: 0}}})
    .composite([{input: mark, left: Math.round((size - w) / 2), top: Math.round((size - h) / 2)}])
    .png({compressionLevel: 9})
    .toBuffer();
}

// An ICO file holding PNG images (every browser in use reads PNG-in-ICO).
function ico(images) {
  const head = Buffer.alloc(6 + 16 * images.length);
  head.writeUInt16LE(0, 0);
  head.writeUInt16LE(1, 2);
  head.writeUInt16LE(images.length, 4);
  let offset = head.length;
  images.forEach(({size, png}, i) => {
    const e = 6 + 16 * i;
    head.writeUInt8(size >= 256 ? 0 : size, e);
    head.writeUInt8(size >= 256 ? 0 : size, e + 1);
    head.writeUInt8(0, e + 2);
    head.writeUInt8(0, e + 3);
    head.writeUInt16LE(1, e + 4);
    head.writeUInt16LE(32, e + 6);
    head.writeUInt32LE(png.length, e + 8);
    head.writeUInt32LE(offset, e + 12);
    offset += png.length;
  });
  return Buffer.concat([head, ...images.map((x) => x.png)]);
}

const sizes = [16, 32, 48];
const images = [];
for (const size of sizes) images.push({size, png: await square(size, 1)});
writeFileSync(join(PUBLIC, 'favicon.ico'), ico(images));
writeFileSync(join(PUBLIC, 'apple-touch-icon.png'), await square(180, 0.72, PAPER));
console.log(`favicon: favicon.ico (${sizes.join(', ')} px), apple-touch-icon.png (180 px)`);
