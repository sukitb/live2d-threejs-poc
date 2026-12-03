// Downloads portrait Spine assets (.skel/.atlas/.png) for one NIKKE character from nikke-db
// into public/l2d/<id>/. Assets are Shift Up's copyright: keep them local, do not redistribute.
// Usage: node scripts/fetch-nikke.mjs c330
import { mkdir, writeFile } from "node:fs/promises";

const id = process.argv[2];
if (!id) {
	console.error("usage: node scripts/fetch-nikke.mjs <character-id, e.g. c330>");
	process.exit(1);
}

const base = `https://raw.githubusercontent.com/Nikke-db/Nikke-db.github.io/main/l2d/${id}`;
const dir = `public/l2d/${id}`;

async function download(name) {
	const res = await fetch(`${base}/${name}`);
	if (!res.ok) throw new Error(`${name}: HTTP ${res.status}`);
	return [name, Buffer.from(await res.arrayBuffer())];
}

let files;
try {
	const atlasFile = await download(`${id}_00.atlas`);
	// Page lines are the non-indented lines followed by a "size:" line.
	const lines = atlasFile[1].toString("utf8").replace(/^\uFEFF/, "").split(/\r?\n/);
	const pages = lines.filter((l, i) => l.trim() && lines[i + 1]?.startsWith("size:"));
	files = [atlasFile, ...(await Promise.all([`${id}_00.skel`, ...pages.map(p => p.trim())].map(download)))];
} catch (e) {
	console.error(`${id}: ${e.message} (see https://github.com/Nikke-db/Nikke-db.github.io/tree/main/l2d for valid ids)`);
	process.exit(1);
}

// Write only after every file downloaded, so a bad id leaves no partial folder behind.
await mkdir(dir, { recursive: true });
for (const [name, buf] of files) await writeFile(`${dir}/${name}`, buf);
console.log(`saved ${id}: ${files.map(f => f[0]).join(", ")} -> ${dir}`);
