// Spine runtimes must match the skeleton's major.minor version: NIKKE assets are 4.0/4.1 binary
// .skel, our generated OC rigs are 4.2 JSON. Both runtimes share one three.js scene.
import * as THREE from "three";
import * as spine42 from "@esotericsoftware/spine-threejs";
import * as spine41 from "spine-threejs-41";
import "./spine41-compat";

export interface Character {
	mesh: THREE.Object3D;
	version: string;
	animations: string[];
	setAnimation(name: string): void;
	update(dt: number): void;
	/** setup-pose bounds in skeleton units: x, y = bottom-left */
	bounds: { x: number; y: number; w: number; h: number };
	dispose(): void;
}

export interface SkeletonSource {
	base: string; // URL prefix the atlas and its pages are relative to
	atlasFile: string;
	skeleton: Uint8Array | object; // binary .skel or parsed .json
	version: string;
}

// Binary .skel starts with an 8-byte hash string then the editor version string, e.g. "4.1.20".
export function skelVersion(bytes: Uint8Array): string | undefined {
	const head = new TextDecoder("latin1").decode(bytes.subarray(0, 64));
	return head.match(/\d+\.\d+\.\d+/)?.[0];
}

export function jsonVersion(json: unknown): string | undefined {
	if (!json || typeof json !== "object" || !("skeleton" in json)) return undefined;
	const header = json.skeleton;
	if (!header || typeof header !== "object" || !("spine" in header)) return undefined;
	return typeof header.spine === "string" ? header.spine : undefined;
}

export async function createCharacter(src: SkeletonSource): Promise<Character> {
	if (src.version.startsWith("4.2.")) return create42(src);
	if (src.version.startsWith("4.1.")) return create41(src);
	throw new Error(`Spine ${src.version} is not supported (viewer has 4.1 and 4.2 runtimes)`);
}

// Atlases ship with `filter:Linear,Linear` (no mipmaps): a 2048 px page aliases badly when the
// model is drawn smaller than the texture. Premultiplied textures filter correctly through mipmaps.
function useMipmaps(textures: THREE.Texture[]) {
	for (const tex of textures) {
		tex.minFilter = THREE.LinearMipmapLinearFilter;
		tex.needsUpdate = true;
	}
}

async function create42(src: SkeletonSource): Promise<Character> {
	const assets = new spine42.AssetManager(src.base);
	assets.loadTextureAtlas(src.atlasFile);
	await assets.loadAll();
	const atlas = assets.require(src.atlasFile) as spine42.TextureAtlas;
	const textures = atlas.pages.map(p => (p.texture as spine42.ThreeJsTexture).texture);
	useMipmaps(textures);
	const loader = new spine42.AtlasAttachmentLoader(atlas);
	const data = src.skeleton instanceof Uint8Array
		? new spine42.SkeletonBinary(loader).readSkeletonData(src.skeleton)
		: new spine42.SkeletonJson(loader).readSkeletonData(src.skeleton);
	const mesh = new spine42.SkeletonMesh({ skeletonData: data });
	mesh.skeleton.setToSetupPose();
	mesh.skeleton.updateWorldTransform(spine42.Physics.reset);
	const offset = new spine42.Vector2(), size = new spine42.Vector2();
	mesh.skeleton.getBounds(offset, size, []);
	return {
		mesh,
		version: data.version ?? src.version,
		animations: data.animations.map(a => a.name),
		setAnimation: name => void mesh.state.setAnimation(0, name, true),
		update: dt => mesh.update(dt),
		bounds: { x: offset.x, y: offset.y, w: size.x, h: size.y },
		dispose: () => mesh.dispose(),
	};
}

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

async function create41(src: SkeletonSource): Promise<Character> {
	const assets = new spine41.AssetManager(src.base);
	assets.loadTextureAtlas(src.atlasFile);
	await assets.loadAll();
	const atlas = assets.require(src.atlasFile) as spine41.TextureAtlas;
	useMipmaps(atlas.pages.map(p => (p.texture as spine41.ThreeJsTexture).texture as unknown as THREE.Texture));

	const loader = new spine41.AtlasAttachmentLoader(atlas);
	const data = src.skeleton instanceof Uint8Array
		? new spine41.SkeletonBinary(loader).readSkeletonData(src.skeleton)
		: new spine41.SkeletonJson(loader).readSkeletonData(src.skeleton);
	const mesh = new spine41.SkeletonMesh(data, pmaCustomizer);
	mesh.zOffset = 0; // depth is not written; draw order alone decides layering
	mesh.skeleton.setToSetupPose();
	mesh.skeleton.updateWorldTransform();
	const offset = new spine41.Vector2(), size = new spine41.Vector2();
	mesh.skeleton.getBounds(offset, size, []);
	return {
		mesh: mesh as unknown as THREE.Object3D,
		version: data.version ?? src.version,
		animations: data.animations.map(a => a.name),
		setAnimation: name => void mesh.state.setAnimation(0, name, true),
		update: dt => mesh.update(dt),
		bounds: { x: offset.x, y: offset.y, w: size.x, h: size.y },
		dispose: () => mesh.dispose(),
	};
}
