const globeSize = 384;
const radius = 194;
const centerX = 406;
const centerY = 213;
const fullTurn = 2 * Math.PI;

export type EarthSurface = (ctx: CanvasRenderingContext2D, longitude: number) => void;

function makeProjection(size: number, textureWidth: number, textureHeight: number) {
  const count = size * size;
  const rowOffsets = new Int32Array(count).fill(-1);
  const columns = new Uint16Array(count);
  const light = new Float32Array(count);
  const rim = new Float32Array(count);
  const alpha = new Uint8Array(count);
  const tilt = .43;
  const roll = -.23;
  const sinTilt = Math.sin(tilt);
  const cosTilt = Math.cos(tilt);
  const sinRoll = Math.sin(roll);
  const cosRoll = Math.cos(roll);

  for (let i = 0; i < count; i++) {
    const x = ((i % size) + .5) * 2 / size - 1;
    const y = 1 - (Math.floor(i / size) + .5) * 2 / size;
    const squared = x * x + y * y;
    if (squared >= 1) continue;
    const z = Math.sqrt(1 - squared);
    const east = x * cosRoll + y * sinRoll;
    const north = y * cosRoll - x * sinRoll;
    const latitude = Math.asin(north * cosTilt + z * sinTilt);
    const longitude = Math.atan2(east, z * cosTilt - north * sinTilt);
    const row = Math.min(textureHeight - 1, Math.floor((.5 - latitude / Math.PI) * textureHeight));
    rowOffsets[i] = row * textureWidth;
    columns[i] = Math.min(textureWidth - 1, Math.floor((.5 + longitude / fullTurn) * textureWidth));
    light[i] = .48 + Math.max(0, -.48 * x + .53 * y + .55 * z) * .72;
    rim[i] = (1 - z) ** 5 * (.2 + .8 * Math.max(0, -.37 * x + .84 * y));
    alpha[i] = Math.min(255, (1 - squared) * size * 65);
  }
  return { rowOffsets, columns, light, rim, alpha };
}

export function makeEarthSurface(document: Document, texture: HTMLImageElement): EarthSurface | undefined {
  const width = texture.naturalWidth;
  const height = texture.naturalHeight;
  if (width === 0 || height === 0) return;
  const source = document.createElement("canvas");
  source.width = width;
  source.height = height;
  const sourceContext = source.getContext("2d", { willReadFrequently: true });
  const globe = document.createElement("canvas");
  globe.width = globe.height = globeSize;
  const globeContext = globe.getContext("2d");
  if (!sourceContext || !globeContext) return;

  sourceContext.drawImage(texture, 0, 0);
  const map = sourceContext.getImageData(0, 0, width, height).data;
  const frame = globeContext.createImageData(globeSize, globeSize);
  const { rowOffsets, columns, light, rim, alpha } = makeProjection(globeSize, width, height);
  let previous = -1;

  return (ctx, longitude) => {
    const rotation = Math.round(longitude * width / fullTurn);
    const shift = ((rotation % width) + width) % width;
    if (shift !== previous) {
      for (let i = 0; i < rowOffsets.length; i++) {
        const row = rowOffsets[i] ?? -1;
        if (row < 0) continue;
        const index = (row + ((columns[i] ?? 0) + shift) % width) * 4;
        const red = map[index] ?? 0;
        const green = map[index + 1] ?? 0;
        const blue = map[index + 2] ?? 0;
        const daylight = light[i] ?? 0;
        const atmosphere = rim[i] ?? 0;
        const city = Math.max(0, red - blue * .54 - 12);
        const pixel = i * 4;
        frame.data[pixel] = 10 + red * daylight + city * .82 + atmosphere * 124;
        frame.data[pixel + 1] = 8 + green * daylight * .82 + city * .31 + atmosphere * 129;
        frame.data[pixel + 2] = 18 + blue * daylight * 1.27 + city * .91 + atmosphere * 212;
        frame.data[pixel + 3] = alpha[i] ?? 0;
      }
      globeContext.putImageData(frame, 0, 0);
      previous = shift;
    }
    ctx.drawImage(globe, centerX - radius, centerY - radius, radius * 2, radius * 2);
  };
}

export function drawChaseEarth(ctx: CanvasRenderingContext2D, time: number, pan: number, surface?: EarthSurface) {
  const atmosphere = ctx.createRadialGradient(centerX, centerY, radius - 2, centerX, centerY, radius + 28);
  atmosphere.addColorStop(0, "#8e84ef94");
  atmosphere.addColorStop(.16, "#738cff46");
  atmosphere.addColorStop(.6, "#9e63e010");
  atmosphere.addColorStop(1, "#9e63e000");
  ctx.fillStyle = atmosphere;
  ctx.beginPath();
  ctx.arc(centerX, centerY, radius + 28, 0, fullTurn);
  ctx.fill();

  const ocean = ctx.createRadialGradient(centerX - 94, centerY - 121, 6, centerX, centerY, radius);
  ocean.addColorStop(0, "#35284d");
  ocean.addColorStop(1, "#100d26");
  ctx.fillStyle = ocean;
  ctx.beginPath();
  ctx.arc(centerX, centerY, radius, 0, fullTurn);
  ctx.fill();

  surface?.(ctx, -.62 + time * .17 + pan * Math.PI);

  const rim = ctx.createLinearGradient(centerX - radius, centerY - radius, centerX + radius, centerY + radius);
  rim.addColorStop(0, "#c8c7ffdc");
  rim.addColorStop(.48, "#936deb55");
  rim.addColorStop(1, "#44236621");
  ctx.strokeStyle = rim;
  ctx.lineWidth = 1.3;
  ctx.stroke();
}
