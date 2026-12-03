import * as THREE from "three";
import {
	AssetManager,
	AtlasAttachmentLoader,
	SkeletonBinary,
	SkeletonMesh,
	TextureAtlas,
	ThreeJsTexture,
	Vector2,
} from "@esotericsoftware/spine-threejs";

const RUNTIME_VERSION = "4.1";

const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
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

// NIKKE atlases are exported with `pma:true`. spine-threejs 4.1 ignores that flag: its shader
// multiplies the texture by a straight-alpha vertex color and blends with SrcAlpha, which gives
// dark fringes. Premultiply the vertex color and let three use ONE/ONE_MINUS_SRC_ALPHA blending.
function pmaCustomizer(params: THREE.ShaderMaterialParameters) {
	params.premultipliedAlpha = true;
	params.depthWrite = false;
	params.fragmentShader = params.fragmentShader!.replace(
		"gl_FragColor = texture2D(map, vUv)*vColor;",
		"gl_FragColor = texture2D(map, vUv)*vec4(vColor.rgb*vColor.a, vColor.a);",
	);
}

// Binary .skel starts with an 8-byte hash string then the editor version string, e.g. "4.1.20".
function skelVersion(bytes: Uint8Array): string | undefined {
	const head = new TextDecoder("latin1").decode(bytes.subarray(0, 64));
	return head.match(/\d+\.\d+\.\d+/)?.[0];
}

const ui = {
	char: document.querySelector<HTMLInputElement>("#char")!,
	load: document.querySelector<HTMLButtonElement>("#load")!,
	anim: document.querySelector<HTMLSelectElement>("#anim")!,
	status: document.querySelector<HTMLSpanElement>("#status")!,
};

let current: SkeletonMesh | undefined;

// Assets saved by scripts/fetch-nikke.mjs are used first; otherwise they stream straight from
// nikke-db (raw.githubusercontent.com serves `Access-Control-Allow-Origin: *`).
const SOURCES = [
	(id: string) => `/l2d/${id}/`,
	(id: string) => `https://raw.githubusercontent.com/Nikke-db/Nikke-db.github.io/main/l2d/${id}/`,
];

async function loadAssets(id: string, skelFile: string, atlasFile: string) {
	for (const source of SOURCES) {
		const assets = new AssetManager(source(id));
		assets.loadBinary(skelFile);
		assets.loadTextureAtlas(atlasFile);
		try {
			await assets.loadAll();
			return assets;
		} catch {
			assets.dispose();
		}
	}
	throw new Error(`${id} not found locally or on nikke-db`);
}

async function loadCharacter(id: string) {
	ui.status.textContent = "loading…";
	const skelFile = `${id}_00.skel`;
	const atlasFile = `${id}_00.atlas`;
	const assets = await loadAssets(id, skelFile, atlasFile);

	const bytes = assets.require(skelFile) as Uint8Array;
	const version = skelVersion(bytes);
	if (!version?.startsWith(RUNTIME_VERSION + "."))
		throw new Error(`${id} is Spine ${version ?? "?"}, runtime is ${RUNTIME_VERSION}`);

	const atlas = assets.require(atlasFile) as TextureAtlas;
	// Atlas says `filter:Linear,Linear` (no mipmaps): the 2048px page aliases badly when the model
	// is drawn smaller than texture size. PMA textures filter correctly through mipmaps.
	for (const page of atlas.pages) {
		const tex = (page.texture as ThreeJsTexture).texture;
		tex.minFilter = THREE.LinearMipmapLinearFilter;
		tex.needsUpdate = true;
	}
	const data = new SkeletonBinary(new AtlasAttachmentLoader(atlas)).readSkeletonData(bytes);

	if (current) {
		scene.remove(current);
		current.dispose();
	}
	const mesh = new SkeletonMesh(data, pmaCustomizer);
	mesh.zOffset = 0; // depth is not written; draw order alone decides layering
	scene.add(mesh);
	current = mesh;

	ui.anim.replaceChildren(...data.animations.map(a => new Option(a.name, a.name)));
	const idle = data.findAnimation("idle") ?? data.animations[0];
	if (idle) {
		ui.anim.value = idle.name;
		mesh.state.setAnimation(0, idle.name, true);
	}

	// Frame the setup-pose bounds.
	mesh.skeleton.setToSetupPose();
	mesh.skeleton.updateWorldTransform();
	const offset = new Vector2(), size = new Vector2();
	mesh.skeleton.getBounds(offset, size, []);
	viewCenter.set(offset.x + size.x / 2, offset.y + size.y / 2);
	viewHeight = Math.max(size.y, size.x * innerHeight / innerWidth) * 1.05;
	updateCamera();

	ui.status.textContent = "";
	console.log(`${id}: Spine ${version}, animations:`, data.animations.map(a => a.name));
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
ui.anim.onchange = () => current?.state.setAnimation(0, ui.anim.value, true);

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
