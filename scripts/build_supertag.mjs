// Builds the public Super Tag served to every client site: node scripts/build_supertag.mjs [--check]
// --check writes nothing: it fails when the minified file does not match the source or is over the weight limit.
import {readFileSync, writeFileSync} from 'node:fs';
import {gzipSync} from 'node:zlib';
import {fileURLToPath} from 'node:url';
import {transformSync} from 'esbuild';

const LIMIT = 9 * 1024;
const folder = new URL('../aicentralv2/static/cadu_connect/', import.meta.url);
const source = fileURLToPath(new URL('cadu-supertag-v1.js', folder));
const target = fileURLToPath(new URL('cadu-supertag-v1.min.js', folder));

const {code} = transformSync(readFileSync(source, 'utf8'), {minify: true, target: 'es2015', charset: 'utf8', legalComments: 'none'});
const weight = gzipSync(code, {level: 9}).length;
if (weight > LIMIT) {
  console.error(`Super Tag com ${weight} bytes comprimida; o limite é ${LIMIT}.`);
  process.exit(1);
}
if (process.argv.includes('--check')) {
  if (readFileSync(target, 'utf8') !== code) {
    console.error('cadu-supertag-v1.min.js não corresponde à fonte: rode npm run build:supertag.');
    process.exit(1);
  }
} else writeFileSync(target, code);
console.log(`supertag: ${code.length} bytes, ${weight} comprimida (limite ${LIMIT})`);
