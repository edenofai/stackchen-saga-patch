// Design proposals for the Saga face. Each one changes a copy of the robot's art; none is on the robot yet.
// Numbers follow the design review. demo: [ms, mood] steps, played in a loop of `loop` ms at `speed`; the first
// mood has rested `rested` ms when the loop starts.
(function (Saga) {
  "use strict";
  // { id, number, title, why, demo, apply(art) }. The first round (5 to 12b) is decided: what was approved is on the
  // robot, and so in Saga.firmwareArt().
  Saga.PROPOSALS = [];

  // The robot's art with the chosen proposals applied, in list order.
  Saga.artWith = function (ids) {
    const art = Saga.firmwareArt();
    for (const p of Saga.PROPOSALS) if (ids.includes(p.id)) p.apply(art);
    return art;
  };
})((globalThis.Saga = globalThis.Saga || {}));
