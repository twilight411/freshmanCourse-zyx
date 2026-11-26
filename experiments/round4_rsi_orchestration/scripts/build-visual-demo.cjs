const fs = require('node:fs');
const path = require('node:path');
const esbuild = require('./.runtime/managers/node_modules/esbuild');

const visualRoot = path.join(__dirname, 'rsi-data-visual');
const publicDirectory = path.join(__dirname, 'rsi-data-platform', 'public', 'rsi-visual');

const result = esbuild.buildSync({
  absWorkingDir: visualRoot,
  entryPoints: ['demo/index.tsx'],
  outfile: 'index.js',
  bundle: true,
  minify: true,
  platform: 'browser',
  target: 'es2020',
  define: { 'process.env.NODE_ENV': '"production"' },
  loader: { '.svg': 'dataurl', '.png': 'dataurl', '.jpg': 'dataurl' },
  write: false,
});

const template = fs.readFileSync(path.join(visualRoot, 'demo', 'index.html'), 'utf8');
const entryScript = '<script src="./index.tsx"></script>';
if (!template.includes(entryScript)) {
  throw new Error('Could not find the upstream demo entry script.');
}

const inclusion = ['<script src="./index.js"></script>'];
if (result.outputFiles.some(({ path: outputPath }) => path.extname(outputPath) === '.css')) {
  inclusion.unshift('<link rel="stylesheet" href="./index.css" />');
}

fs.mkdirSync(publicDirectory, { recursive: true });
for (const output of result.outputFiles) {
  fs.writeFileSync(path.join(publicDirectory, path.basename(output.path)), output.contents);
}
fs.writeFileSync(path.join(publicDirectory, 'index.html'), template.replace(entryScript, inclusion.join('\n    ')));
console.log(`Built the visual demo in ${publicDirectory}`);
