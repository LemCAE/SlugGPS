// Older servers return the default terrain regardless of the palette query.
export async function darkWalls(blob) {
  if (blob.type === "image/svg+xml") {
    const svg = new DOMParser().parseFromString(await blob.text(), blob.type);
    if (svg.documentElement.localName !== "svg") throw new Error("Invalid terrain SVG");
    for (const wall of svg.querySelectorAll('path[fill="#53706b"]')) {
      const air = wall.parentElement.querySelector('rect[fill="#233833"]');
      if (!air) continue;
      wall.setAttribute("fill", "#233833");
      air.setAttribute("fill", "#53706b");
    }
    return new Blob([new XMLSerializer().serializeToString(svg)], {type: blob.type});
  }

  const bitmap = await createImageBitmap(blob);
  const canvas = document.createElement("canvas");
  canvas.width = bitmap.width;
  canvas.height = bitmap.height;
  const context = canvas.getContext("2d", {willReadFrequently: true});
  try {
    context.drawImage(bitmap, 0, 0);
  } finally {
    bitmap.close();
  }
  const pixels = context.getImageData(0, 0, canvas.width, canvas.height);
  const {data} = pixels;
  const solid = [38, 67, 63], air = [83, 112, 107];
  for (let i = 0; i < data.length; i += 4) {
    const r = data[i], g = data[i + 1], b = data[i + 2], a = data[i + 3];
    if (a === 255 && r === 83 && g === 112 && b === 107) {
      data.set(solid, i);
    } else if (a === 240 && Math.abs(r - 38) <= 1 && Math.abs(g - 67) <= 1 && Math.abs(b - 63) <= 1) {
      // Canvas round-trips translucent input through premultiplied RGB.
      data.set(air, i);
    }
  }
  context.putImageData(pixels, 0, 0);
  const converted = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
  if (!converted) throw new Error("Could not encode terrain PNG");
  return converted;
}
