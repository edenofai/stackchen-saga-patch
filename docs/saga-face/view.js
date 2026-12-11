// Shows a face's coverage as the robot's LCD does: amber on black, decorators on top, scaled up with hard pixels.
(function (Saga) {
  "use strict";
  const AMBER = [0xff, 0xc2, 0x4a];
  const tinted = {};

  function decorator(name) {
    if (tinted[name]) return tinted[name];
    const d = Saga.DECORATORS[name], [r, g, b] = Saga.DRESS[name].color, alpha = atob(d.alpha);
    const canvas = document.createElement("canvas");
    canvas.width = d.w;
    canvas.height = d.h;
    const ctx = canvas.getContext("2d"), image = ctx.createImageData(d.w, d.h);
    for (let i = 0; i < d.w * d.h; i++) image.data.set([r, g, b, alpha.charCodeAt(i)], i * 4);
    ctx.putImageData(image, 0, 0);
    return (tinted[name] = canvas);
  }

  Saga.View = class {
    constructor(canvas, crop = { x: 0, y: 0, w: Saga.W, h: Saga.H }, zoom = 2) {
      Object.assign(this, { canvas, crop, zoom });
      canvas.width = crop.w * zoom;
      canvas.height = crop.h * zoom;
      this.screen = document.createElement("canvas");
      this.screen.width = Saga.W;
      this.screen.height = Saga.H;
      this.ctx = this.screen.getContext("2d");
      this.image = this.ctx.createImageData(Saga.W, Saga.H);
    }

    // decorations: [{ name: "heart" | "shy" | "dizzy", rotation: degrees }]
    show(coverage, decorations = []) {
      const d = this.image.data;
      for (let k = 0; k < coverage.length; k++) {
        const a = coverage[k];
        d[k * 4] = (AMBER[0] * a) / 255;
        d[k * 4 + 1] = (AMBER[1] * a) / 255;
        d[k * 4 + 2] = (AMBER[2] * a) / 255;
        d[k * 4 + 3] = 255;
      }
      this.ctx.putImageData(this.image, 0, 0);
      for (const { name, rotation = 0 } of decorations) {
        const [x, y] = Saga.DRESS[name].at, image = decorator(name);
        // The heart sits alone; blush and spirals mirror to the left. The right spiral is turned 45 degrees on.
        const places = name === "heart" ? [[x, y, rotation]] : [[-x, y, rotation], [x, y, rotation + (name === "dizzy" ? 45 : 0)]];
        for (const [px, py, turn] of places) {
          this.ctx.save();
          this.ctx.translate(Saga.W / 2 + px, Saga.H / 2 + py);
          this.ctx.rotate((turn * Math.PI) / 180);
          this.ctx.drawImage(image, -image.width / 2, -image.height / 2);
          this.ctx.restore();
        }
      }
      const out = this.canvas.getContext("2d"), { x, y, w, h } = this.crop;
      out.imageSmoothingEnabled = false;
      out.drawImage(this.screen, x, y, w, h, 0, 0, this.canvas.width, this.canvas.height);
    }
  };
})((globalThis.Saga = globalThis.Saga || {}));
