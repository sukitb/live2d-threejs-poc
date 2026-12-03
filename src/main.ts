import * as THREE from "three";
import { type Character, type SkeletonSource, createCharacter, jsonVersion, skelVersion } from "./runtimes";

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
// Spine art is authored and blended in sRGB. Keep three out of it: untagged textures plus a
// "linear" output means no conversion anywhere. Tagging the atlas sRGB instead makes three decode
// colors that spine-threejs 4.2 already premultiplied on upload, darkening semi-transparent pixels.
renderer.outputColorSpace = THREE.LinearSRGBColorSpace;
renderer.setPixelRatio(devicePixelRatio);
renderer.setSize(innerWidth, innerHeight);
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
// Orthographic camera in world units = Spine skeleton units (y-up, like three.js).
const camera = new THREE.OrthographicCamera();
camera.position.z = 1000;
let viewHeight = 3000;
const viewCenter = new THREE.Vector2();

function updateCamera() {
	const aspect = innerWidth / innerHeight;
	camera.left = -viewHeight * aspect / 2;
	camera.right = viewHeight * aspect / 2;
	camera.top = viewHeight / 2;
	camera.bottom = -viewHeight / 2;
	camera.position.x = viewCenter.x;
	camera.position.y = viewCenter.y;
	camera.far = 2000;
	camera.updateProjectionMatrix();
}
updateCamera();
addEventListener("resize", () => {
	renderer.setSize(innerWidth, innerHeight);
	updateCamera();
});

const ui = {
	char: document.querySelector<HTMLInputElement>("#char")!,
	load: document.querySelector<HTMLButtonElement>("#load")!,
	anim: document.querySelector<HTMLSelectElement>("#anim")!,
	status: document.querySelector<HTMLSpanElement>("#status")!,
};

let current: Character | undefined;

// Where a character can live, tried in order:
// - NIKKE binary rig saved by scripts/fetch-nikke.mjs: public/l2d/<id>/<id>_00.{skel,atlas}
// - generated OC rig from scripts/rig/build_spine.py: public/l2d/<id>/<id>.{json,atlas}
// - NIKKE rig streamed from nikke-db (raw.githubusercontent.com serves CORS `*`)
function candidates(id: string) {
	const local = `/l2d/${id}/`;
	const remote = `https://raw.githubusercontent.com/Nikke-db/Nikke-db.github.io/main/l2d/${id}/`;
	return [
		{ base: local, skeleton: `${id}_00.skel`, atlas: `${id}_00.atlas` },
		{ base: local, skeleton: `${id}.json`, atlas: `${id}.atlas` },
		{ base: remote, skeleton: `${id}_00.skel`, atlas: `${id}_00.atlas` },
	];
}

async function findSkeleton(id: string): Promise<SkeletonSource> {
	for (const c of candidates(id)) {
		const res = await fetch(c.base + c.skeleton).catch(() => undefined);
		// Vite's dev server answers unknown paths with index.html, so a 200 alone proves nothing.
		if (!res?.ok || res.headers.get("content-type")?.includes("text/html")) continue;
		if (c.skeleton.endsWith(".json")) {
			const json: unknown = await res.json();
			const version = jsonVersion(json);
			if (version && json && typeof json === "object")
				return { base: c.base, atlasFile: c.atlas, skeleton: json, version };
		} else {
			const bytes = new Uint8Array(await res.arrayBuffer());
			const version = skelVersion(bytes);
			if (version) return { base: c.base, atlasFile: c.atlas, skeleton: bytes, version };
		}
	}
	throw new Error(`${id} not found locally or on nikke-db`);
}

async function loadCharacter(id: string) {
	ui.status.textContent = "loading…";
	const character = await createCharacter(await findSkeleton(id));

	if (current) {
		scene.remove(current.mesh);
		current.dispose();
	}
	scene.add(character.mesh);
	current = character;

	ui.anim.replaceChildren(...character.animations.map(name => new Option(name, name)));
	const idle = character.animations.includes("idle") ? "idle" : character.animations[0];
	if (idle) {
		ui.anim.value = idle;
		character.setAnimation(idle);
	}

	// Frame the setup-pose bounds.
	const b = character.bounds;
	viewCenter.set(b.x + b.w / 2, b.y + b.h / 2);
	viewHeight = Math.max(b.h, b.w * innerHeight / innerWidth) * 1.05;
	updateCamera();

	ui.status.textContent = "";
	console.log(`${id}: Spine ${character.version}, animations:`, character.animations);
}

function load() {
	loadCharacter(ui.char.value.trim()).catch(e => {
		ui.status.textContent = String(e.message ?? e);
		console.error(e);
	});
}
ui.load.onclick = load;
ui.char.addEventListener("keydown", e => {
	if (e.key === "Enter") load();
});
ui.anim.onchange = () => current?.setAnimation(ui.anim.value);

// Wheel zoom, drag pan.
renderer.domElement.addEventListener("wheel", e => {
	viewHeight *= Math.exp(e.deltaY * 0.001);
	updateCamera();
}, { passive: true });
renderer.domElement.addEventListener("pointermove", e => {
	if (!(e.buttons & 1)) return;
	const k = viewHeight / innerHeight;
	viewCenter.x -= e.movementX * k;
	viewCenter.y += e.movementY * k;
	updateCamera();
});

let last = performance.now();
renderer.setAnimationLoop(now => {
	current?.update((now - last) / 1000);
	last = now;
	renderer.render(scene, camera);
});

load();
