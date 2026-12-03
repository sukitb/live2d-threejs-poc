import * as THREE from "three";

// spine-threejs 4.1 writes `buffer.updateRange.offset/count`, which three removed in r169 in favour
// of `updateRanges`. Give it a scratch object: with `updateRanges` left empty, three uploads the
// whole buffer on `needsUpdate`, which is exactly what 4.1 asks for. Import before using 4.1 meshes.
for (const proto of [THREE.BufferAttribute.prototype, THREE.InterleavedBuffer.prototype]) {
	if (!("updateRange" in proto)) {
		Object.defineProperty(proto, "updateRange", {
			get() {
				return (this.__spine41UpdateRange ??= { offset: 0, count: -1 });
			},
		});
	}
}
