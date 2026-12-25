import { build } from 'esbuild';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
const root = fileURLToPath(new URL('../../', import.meta.url));
const result = await build({
  entryPoints: [fileURLToPath(new URL('effects.js', import.meta.url))],
  bundle: true, minify: true, format: 'iife', target: 'es2020', write: false,
  banner: { js: '/*! MoltenMetal/LineWaves adapted from React Bits, copyright 2026 David Haz. OGL 1.0.11, Unlicense. See cabinet-effects-LICENSE.txt. */' }
});
const bytes = result.outputFiles[0].contents;
const name = `cabinet-effects-20261014.${createHash('sha256').update(bytes).digest('hex').slice(0, 10)}.js`;
const output = `${root}public-site/assets/${name}`;
if (existsSync(output) && !readFileSync(output).equals(Buffer.from(bytes))) throw new Error('Immutable asset collision');
writeFileSync(output, bytes);
const entry = `${root}public-site/tg/legacy.html`;
let html = readFileSync(entry, 'utf8');
let next = html.replace(/(?:<script src="\.\.\/assets\/cabinet-effects-[^"]+\.js" defer><\/script>|<!-- cabinet-effects -->)/,
  `<script src="../assets/${name}" defer></script>`);
if (next === html && !html.includes(name)) throw new Error('Missing effects entry slot');
const uiSource = `${root}tools/miniapp-ui/cabinet.js`;
if (existsSync(uiSource)) {
  const ui = await build({ entryPoints: [uiSource], bundle: true, minify: true, format: 'iife', target: 'es2020', write: false });
  for (const [extension, content] of [['js', Buffer.from(ui.outputFiles[0].contents)], ['css', readFileSync(`${root}tools/miniapp-ui/cabinet.css`)]]) {
    const asset = `cabinet-access-20261014.${createHash('sha256').update(content).digest('hex').slice(0, 10)}.${extension}`;
    const destination = `${root}public-site/assets/${asset}`;
    if (existsSync(destination) && !readFileSync(destination).equals(content)) throw new Error('Immutable UI asset collision');
    writeFileSync(destination, content);
    next = next.replace(new RegExp(`cabinet-access-[^"/]+\\.${extension}`), asset);
    console.log(`${asset}: ${content.length} bytes`);
  }
}
writeFileSync(entry, next);
console.log(`${name}: ${bytes.length} bytes`);
