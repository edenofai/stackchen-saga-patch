// The closed mouth and the coverage fill, ported from firmware/main/stackchan/lipsync/face.cpp.
// A plain script (not a module) so the page also opens from disk.
(function (Saga) {
  "use strict";
  const kPi = 3.14159265;
  const PARTS = ["width", "height", "shoulder", "taper", "bend", "tilt", "x", "y"];

  // bend, tilt, widen, x, y for each mood, in avatar::Emotion's order.
  Saga.MOUTH_LOOKS = [
    [0, 0, -18, 0, 0], // Neutral
    [12, 0, 5, 0, -1], // Happy
    [-6, 0, -16, 0, 0], // Angry
    [-10, 0, -4, 0, 2], // Sad
    [-1, 1, -24, -6, 1], // Thinking
    [0, 0, -12, 0, 3], // Asleep
    [0, 0, -12, 0, 3], // Tired
  ];

  // The resting (closed) pose in a mood. Rest keeps the whole of the mood's shape.
  Saga.mouthGoal = function (looks, mood) {
    const [bend, tilt, widen, x, y] = looks[mood];
    return { width: 76 + widen, height: 4, shoulder: 0.97, taper: 0, bend, tilt, x, y };
  };

  // A critically damped spring, solved exactly so the step length does not matter.
  Saga.MouthMotion = class {
    constructor(pose) {
      this.pose = { ...pose };
      this.speed = Object.fromEntries(PARTS.map((p) => [p, 0]));
    }
    step(goal, rate, seconds) {
      const decay = Math.exp(-rate * seconds);
      for (const p of PARTS) {
        const away = this.pose[p] - goal[p];
        const pull = this.speed[p] + rate * away;
        this.pose[p] = goal[p] + (away + pull * seconds) * decay;
        this.speed[p] = (this.speed[p] - rate * pull * seconds) * decay;
      }
      return this.pose;
    }
  };
  Saga.MouthMotion.kRest = 32;

  // scale sizes the pose, and its offset, for a bigger face.
  Saga.mouthOutline = function (pose, centre, scale = 1) {
    const kKnots = 48;
    const shoulder = Math.min(Math.max(pose.shoulder, 0), 0.97);
    const turn = (pose.tilt * kPi) / 180, cosine = Math.cos(turn), sine = Math.sin(turn);
    const knot = (i) => {
      const angle = (2 * kPi * i) / kKnots, u = Math.cos(angle), v = Math.sin(angle);
      const x = ((scale * pose.width) / 2) * u * (1 - pose.taper * v);
      const y = scale * (((pose.height / 2) * v) / Math.sqrt(1 - shoulder * u * u) + pose.bend * (0.45 - u * u));
      return { x: centre.x + scale * pose.x + x * cosine - y * sine, y: centre.y + scale * pose.y + x * sine + y * cosine };
    };
    const points = [];
    let before = knot(kKnots - 1), at = knot(0);
    for (let i = 0; i < kKnots; i++) {
      const after = knot((i + 1) % kKnots);
      points.push({ x: (before.x + at.x) / 2, y: (before.y + at.y) / 2 });
      points.push({ x: (before.x + 6 * at.x + after.x) / 8, y: (before.y + 6 * at.y + after.y) / 8 });
      before = at;
      at = after;
    }
    return points;
  };

  // Add a filled, anti-aliased outline to an 8-bit coverage image. Returns the pixels it could have touched.
  Saga.fill = function (points, coverage, width, height) {
    const kRows = 4, kCrossings = 16;
    let left = points[0].x, right = left, top = points[0].y, bottom = top;
    for (const p of points) {
      left = Math.min(left, p.x);
      right = Math.max(right, p.x);
      top = Math.min(top, p.y);
      bottom = Math.max(bottom, p.y);
    }
    const clamp = (v, hi) => Math.min(Math.max(v, 0), hi);
    const box = {
      left: clamp(Math.floor(left), width), top: clamp(Math.floor(top), height),
      right: clamp(Math.ceil(right), width), bottom: clamp(Math.ceil(bottom), height),
    };
    const n = points.length;
    for (let y = box.top; y < box.bottom; y++) {
      for (let row = 0; row < kRows; row++) {
        const level = y + (row + 0.5) / kRows;
        const crossings = [];
        for (let i = 0; i < n && crossings.length < kCrossings; i++) {
          const a = points[i], b = points[(i + 1) % n];
          if ((a.y <= level) !== (b.y <= level)) crossings.push(a.x + ((level - a.y) * (b.x - a.x)) / (b.y - a.y));
        }
        crossings.sort((p, q) => p - q);
        for (let i = 0; i + 1 < crossings.length; i += 2) {
          const from = Math.max(crossings[i], 0), to = Math.min(crossings[i + 1], width);
          for (let x = Math.trunc(from); x < to; x++) {
            const inside = Math.min(to, x + 1) - Math.max(from, x);
            const k = y * width + x;
            coverage[k] = Math.min(255, coverage[k] + Math.trunc((inside * 256) / kRows + 0.5));
          }
        }
      }
    }
    return box;
  };
})((globalThis.Saga = globalThis.Saga || {}));
