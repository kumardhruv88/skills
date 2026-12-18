// Deliberately outdated three.js code (pre-r125 era) for the three_lint.py demo. Do not copy.
/* global THREE */
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
renderer.outputEncoding = THREE.sRGBEncoding;
renderer.physicallyCorrectLights = true;
renderer.gammaOutput = true;

const geometry = new THREE.Geometry();
geometry.vertices.push(new THREE.Vector3(0, 0, 0), new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 1, 0));
geometry.faces.push(new THREE.Face3(0, 1, 2));
geometry.applyMatrix(new THREE.Matrix4().makeRotationX(THREE.Math.degToRad(90)));

const map = new THREE.TextureLoader().load('albedo.jpg');
map.encoding = THREE.sRGBEncoding;

function animate() {
  requestAnimationFrame(animate);
  const ring = new THREE.RingGeometry(1, 2, 64);
  renderer.render(scene, camera);
}
animate();
