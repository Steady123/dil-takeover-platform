/*
 * Centre driving scene: perspective road with ego and neighbour lanes, the
 * ego vehicle sprite and one smoothed lead-vehicle sprite per lane.
 */
(function (Cluster) {
  'use strict';

  const { clamp, resizeCanvas } = Cluster.util;

  const ADJACENT_LANE_FAR_MULTIPLIER = 2.85;
  const ADJACENT_LANE_NEAR_MULTIPLIER = 2.45;
  const LEAD_W_NEAR_PX = 200;
  const LEAD_W_FAR_PX = 42;
  // Aspect (height / width) of the cropped traffic_rear sprite content.
  const LEAD_SPRITE_ASPECT = 0.85;
  // Perspective focal length (in metres) for projecting lead-object
  // distance to screen depth. Larger values flatten the curve; smaller
  // values push mid-range objects further toward the horizon.
  const LEAD_PERSPECTIVE_FOCAL_M = 6;
  // Fraction of the road depth used by the nearest-anchor (distM = 0).
  // Keeping this below 1.0 moves the "zero distance" point a bit
  // forward into the scene so that even very close objects do not sit
  // right on top of the ego vehicle.
  const LEAD_NEAR_ANCHOR_T = 0.82;
  // Per-frame smoothing factor for lead-object distance interpolation.
  // ~0.18 reaches the target in ~12 frames (≈200 ms at 60 Hz), which
  // matches the ~5 Hz snapshot push rate without visible jumps.
  const LEAD_DISTANCE_SMOOTHING = 0.18;
  const LEAD_DISTANCE_SNAP_THRESHOLD_M = 0.05;
  // When a far target distance disappears, ease the sprite past the
  // horizon (100 m) before dropping it, so objects fade naturally
  // instead of popping out.
  const LEAD_DISTANCE_DROP_M = 105;
  // When a near target disappears (i.e. the ego has overtaken it),
  // drift the sprite slightly past the near anchor so it slides off
  // the bottom of the scene instead of rewinding toward the horizon.
  // Must stay > -LEAD_PERSPECTIVE_FOCAL_M to avoid divide-by-zero in
  // the perspective projection.
  const LEAD_DISTANCE_PASS_M = -3;
  // Distance threshold (m) below which a vanished target is treated
  // as "overtaken" rather than "lost over the horizon".
  const LEAD_DISTANCE_PASS_THRESHOLD_M = 25;
  // Per-frame decay of the fade-out alpha while a lead is exiting,
  // and the alpha at which we stop drawing the sprite entirely.
  const LEAD_FADE_DECAY = 0.12;
  const LEAD_FADE_MIN = 0.03;
  // When a new target appears, start the animation slightly behind
  // the real distance so the sprite eases forward into view.
  const LEAD_DISTANCE_SPAWN_OFFSET_M = 15;

  // Image paths resolve against the page URL, i.e. the cluster_ui/ folder.
  const vehicleSprites = {
    ego: { img: null, src: 'ego.png', crop: { sx: 4, sy: 0, sw: 1522, sh: 1024 } },
    traffic: { img: null, src: 'traffic_rear.png', crop: { sx: 80, sy: 1, sw: 1206, sh: 1022 } },
  };

  const canvas = document.getElementById('scene-canvas');
  const sceneCtx = canvas.getContext('2d');

  // Per-lane lead-object distance state: null when no object is
  // present in that lane. `leadTargetM` is the latest distance from
  // the snapshot; `leadAnimM` is the smoothed value used for drawing.
  const leadTargetM = { '-1': null, '0': null, '1': null };
  const leadAnimM = { '-1': null, '0': null, '1': null };
  // Per-lane fade-out alpha (1 = fully visible). Decays while the
  // sprite is exiting the scene (either over the horizon or past the
  // ego) so the sprite never pops out abruptly.
  const leadAlpha = { '-1': 1, '0': 1, '1': 1 };
  // Per-lane exit direction: 'down' = passed by the ego (drift toward
  // LEAD_DISTANCE_PASS_M), 'up' = lost beyond the horizon (drift
  // toward LEAD_DISTANCE_DROP_M). null when the lane is tracking a
  // live target.
  const leadExitDir = { '-1': null, '0': null, '1': null };

  function loadSprite(sprite) {
    const img = new Image();
    img.onload = () => {
      sprite.img = img;
      const lastSnap = Cluster.getLastSnapshot();
      if (lastSnap) drawScene(lastSnap);
    };
    img.src = sprite.src;
  }

  // Reused offscreen canvas for vehicle-sprite tinting. Allocating a new
  // canvas every frame (60fps, multiple sprites) churns the GC, so keep one
  // around and only grow it when a larger sprite needs to be rendered.
  const _tintCanvas = document.createElement('canvas');

  function drawVehicleSprite(ctx, sprite, width, height, alpha = 1, tint = null) {
    if (!sprite.img) return;
    ctx.save();
    ctx.globalAlpha *= alpha;
    if (tint) {
      // Render the sprite into an offscreen canvas with a grayscale filter
      // and a translucent grey overlay so road objects look distinct from
      // the player's ego vehicle even when they share the same sprite.
      const off = _tintCanvas;
      const ow = Math.max(1, Math.round(width));
      const oh = Math.max(1, Math.round(height));
      if (off.width < ow) off.width = ow;
      if (off.height < oh) off.height = oh;
      const offCtx = off.getContext('2d');
      offCtx.clearRect(0, 0, ow, oh);
      offCtx.filter = 'grayscale(1) brightness(0.75)';
      offCtx.drawImage(
        sprite.img, sprite.crop.sx, sprite.crop.sy, sprite.crop.sw, sprite.crop.sh,
        0, 0, ow, oh,
      );
      offCtx.filter = 'none';
      offCtx.globalCompositeOperation = 'source-atop';
      offCtx.fillStyle = tint;
      offCtx.fillRect(0, 0, ow, oh);
      offCtx.globalCompositeOperation = 'source-over';
      ctx.drawImage(off, 0, 0, ow, oh, -width / 2, -height / 2, width, height);
    } else {
      ctx.drawImage(sprite.img, sprite.crop.sx, sprite.crop.sy, sprite.crop.sw, sprite.crop.sh, -width / 2, -height / 2, width, height);
    }
    ctx.restore();
  }

  function drawScene(snap) {
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    sceneCtx.clearRect(0, 0, w, h);
    const cx = w / 2;
    const horizonY = h * 0.31;
    const nearY = h * 0.93;
    const laneHalfNear = w * 0.18;
    const laneHalfFar = w * 0.045;
    const isAuto = snap && (snap.auto_state === 'AUTOMATED_DRIVING' || snap.auto_state === 'RE_ENGAGING');

    const ambient = sceneCtx.createRadialGradient(cx, h * 0.44, 0, cx, h * 0.46, w * 0.54);
    ambient.addColorStop(0, 'rgba(18,22,26,0.58)');
    ambient.addColorStop(0.5, 'rgba(10,12,14,0.28)');
    ambient.addColorStop(1, 'rgba(0,0,0,0)');
    sceneCtx.fillStyle = ambient;
    sceneCtx.fillRect(0, 0, w, h);

    const nearX = (mul) => cx + mul * laneHalfNear;
    const farX = (mul) => cx + mul * laneHalfFar;

    const hasRight = !!(snap && snap.neighbour_lane_right === true);
    const hasLeft = !!(snap && snap.neighbour_lane_left === true);
    const rightFarMul = hasRight ? ADJACENT_LANE_FAR_MULTIPLIER : 1;
    const rightNearMul = hasRight ? ADJACENT_LANE_NEAR_MULTIPLIER : 1;
    const leftFarMul = hasLeft ? ADJACENT_LANE_FAR_MULTIPLIER : 1;
    const leftNearMul = hasLeft ? ADJACENT_LANE_NEAR_MULTIPLIER : 1;

    const road = sceneCtx.createLinearGradient(0, horizonY, 0, nearY);
    road.addColorStop(0, 'rgba(50,54,58,0.0)');
    road.addColorStop(0.18, 'rgba(50,54,58,0.04)');
    road.addColorStop(0.5, 'rgba(52,56,60,0.22)');
    road.addColorStop(0.7, 'rgba(68,72,76,0.32)');
    road.addColorStop(1, 'rgba(72,76,80,0.0)');
    sceneCtx.fillStyle = road;
    sceneCtx.beginPath();
    sceneCtx.moveTo(farX(-leftFarMul), horizonY);
    sceneCtx.lineTo(farX(rightFarMul), horizonY);
    sceneCtx.lineTo(nearX(rightNearMul), nearY);
    sceneCtx.lineTo(nearX(-leftNearMul), nearY);
    sceneCtx.closePath();
    sceneCtx.fill();
    const laneGradient = sceneCtx.createLinearGradient(0, horizonY, 0, nearY);
    laneGradient.addColorStop(0, 'rgba(190,196,198,0.0)');
    laneGradient.addColorStop(0.25, 'rgba(190,196,198,0.06)');
    laneGradient.addColorStop(0.7, isAuto ? 'rgba(115,215,232,0.72)' : 'rgba(210,214,216,0.52)');
    laneGradient.addColorStop(1, isAuto ? 'rgba(115,215,232,0.0)' : 'rgba(210,214,216,0.0)');
    sceneCtx.save();
    sceneCtx.lineCap = 'round';
    sceneCtx.strokeStyle = laneGradient;
    sceneCtx.lineWidth = 2.5;
    for (const mul of [-1, 1]) {
      sceneCtx.beginPath();
      sceneCtx.moveTo(farX(mul), horizonY);
      sceneCtx.lineTo(nearX(mul), nearY);
      sceneCtx.stroke();
    }
    const neighbourGradient = sceneCtx.createLinearGradient(0, horizonY, 0, nearY);
    neighbourGradient.addColorStop(0, 'rgba(155,160,164,0.0)');
    neighbourGradient.addColorStop(0.25, 'rgba(155,160,164,0.04)');
    neighbourGradient.addColorStop(0.7, 'rgba(180,186,190,0.32)');
    neighbourGradient.addColorStop(1, 'rgba(180,186,190,0.0)');
    function drawNeighbourLane(side, valid) {
      if (!valid) return;
      sceneCtx.strokeStyle = neighbourGradient;
      sceneCtx.lineWidth = 1.5;
      sceneCtx.setLineDash([]);
      sceneCtx.beginPath();
      sceneCtx.moveTo(farX(side * ADJACENT_LANE_FAR_MULTIPLIER), horizonY);
      sceneCtx.lineTo(nearX(side * ADJACENT_LANE_NEAR_MULTIPLIER), nearY);
      sceneCtx.stroke();
    }
    drawNeighbourLane(1, hasRight);
    drawNeighbourLane(-1, hasLeft);
    sceneCtx.restore();

    // Lead vehicles: render at most one sprite per lane that currently
    // reports a finite distance. Each lane is locked to its own
    // perspective centre, so sprites never jump between lanes as the
    // ObjByLane channels swap. Objects closer than 1 m are treated as
    // "no object" — they vanish immediately with no fade or debounce.
    function laneCentreXAt(lateral, y) {
      // lateral in [-1, +1]: -1 = left neighbour centre, 0 = ego centre,
      // +1 = right neighbour centre. Mirrors the perspective math used
      // for the lane stripes.
      const farMul = lateral * (1 + ADJACENT_LANE_FAR_MULTIPLIER) / 2;
      const nearMul = lateral * (1 + ADJACENT_LANE_NEAR_MULTIPLIER) / 2;
      const farCentreX = farX(farMul);
      const nearCentreX = nearX(nearMul);
      const tY = clamp((y - horizonY) / (nearY - horizonY), 0, 1);
      return farCentreX + (nearCentreX - farCentreX) * tY;
    }

    const perLane = [
      { dist: leadAnimM['-1'], available: hasLeft, lateral: -1, alpha: leadAlpha['-1'] },
      { dist: leadAnimM['0'], available: true, lateral: 0, alpha: leadAlpha['0'] },
      { dist: leadAnimM['1'], available: hasRight, lateral: 1, alpha: leadAlpha['1'] },
    ];
    const leadsToDraw = [];
    for (const o of perLane) {
      if (!o.available) continue;
      if (typeof o.dist !== 'number' || !isFinite(o.dist)) continue;
      // Allow slightly negative distances so an overtaken sprite can
      // slide past the bottom of the scene; clamp the upper bound to
      // the horizon and keep us well clear of the perspective focal
      // singularity at -LEAD_PERSPECTIVE_FOCAL_M.
      leadsToDraw.push({
        distM: clamp(o.dist, LEAD_DISTANCE_PASS_M, 100),
        lateral: o.lateral,
        alpha: o.alpha,
      });
    }

    // Draw farther sprites first so nearer ones overlap them naturally.
    leadsToDraw.sort((a, b) => b.distM - a.distM);
    // Perspective-scaled sprite size and position: tLead follows a
    // pinhole-style 1/(1 + d/f) curve scaled by LEAD_NEAR_ANCHOR_T so
    // distM=0 sits a bit forward of the road's near edge and objects
    // with a decent distance are pushed visibly toward the horizon
    // (instead of crowding the ego vehicle).
    for (const lead of leadsToDraw) {
      const tLead = LEAD_NEAR_ANCHOR_T
        * LEAD_PERSPECTIVE_FOCAL_M
        / (LEAD_PERSPECTIVE_FOCAL_M + lead.distM);
      const leadY = horizonY + (nearY - horizonY) * tLead;
      const leadX = laneCentreXAt(lead.lateral, leadY);
      const leadW = LEAD_W_FAR_PX + (LEAD_W_NEAR_PX - LEAD_W_FAR_PX) * tLead;
      const leadH = leadW * LEAD_SPRITE_ASPECT;
      sceneCtx.save();
      sceneCtx.translate(leadX, leadY);
      drawVehicleSprite(sceneCtx, vehicleSprites.traffic, leadW, leadH, 0.9 * lead.alpha, 'rgba(120,128,134,0.55)');
      sceneCtx.restore();
    }

    const egoW = Math.min(w * 0.55, 220);
    sceneCtx.save();
    sceneCtx.translate(cx, h - egoW * 0.25);
    drawVehicleSprite(sceneCtx, vehicleSprites.ego, egoW * 1.25, egoW * 0.84, 0.96);
    sceneCtx.restore();
  }

  function normaliseLeadDistance(value) {
    if (typeof value !== 'number' || !isFinite(value) || value <= 1) return null;
    return value;
  }

  function updateLeadTargets(snap) {
    leadTargetM['-1'] = normaliseLeadDistance(snap && snap.lead_left_distance_m);
    leadTargetM['0'] = normaliseLeadDistance(snap && snap.lead_center_distance_m);
    leadTargetM['1'] = normaliseLeadDistance(snap && snap.lead_right_distance_m);
  }

  function stepLeadDistance(lateral) {
    const key = String(lateral);
    const tgt = leadTargetM[key];
    let cur = leadAnimM[key];
    if (tgt == null && cur == null) {
      leadExitDir[key] = null;
      leadAlpha[key] = 1;
      return;
    }
    if (tgt == null) {
      // Object disappeared. If it was close to the ego, treat it as
      // an overtake and slide the sprite past the bottom of the
      // scene; otherwise fade it back over the horizon. The
      // direction is latched on the first frame of the exit so a
      // sprite mid-fade doesn't reverse course.
      if (leadExitDir[key] == null) {
        leadExitDir[key] = cur <= LEAD_DISTANCE_PASS_THRESHOLD_M ? 'down' : 'up';
      }
      const exitTarget = leadExitDir[key] === 'down'
        ? LEAD_DISTANCE_PASS_M
        : LEAD_DISTANCE_DROP_M;
      cur += (exitTarget - cur) * LEAD_DISTANCE_SMOOTHING;
      leadAlpha[key] *= (1 - LEAD_FADE_DECAY);
      const finished = leadExitDir[key] === 'down'
        ? cur <= LEAD_DISTANCE_PASS_M + 0.2
        : cur >= 100;
      if (finished || leadAlpha[key] <= LEAD_FADE_MIN) {
        leadAnimM[key] = null;
        leadExitDir[key] = null;
        leadAlpha[key] = 1;
      } else {
        leadAnimM[key] = cur;
      }
      return;
    }
    leadExitDir[key] = null;
    leadAlpha[key] = 1;
    if (cur == null) {
      // New object — start a bit beyond its real distance so it
      // eases forward into view instead of appearing in place.
      cur = Math.min(LEAD_DISTANCE_DROP_M, tgt + LEAD_DISTANCE_SPAWN_OFFSET_M);
    }
    let next = cur + (tgt - cur) * LEAD_DISTANCE_SMOOTHING;
    if (Math.abs(tgt - next) < LEAD_DISTANCE_SNAP_THRESHOLD_M) next = tgt;
    leadAnimM[key] = next;
  }

  function animateScene() {
    stepLeadDistance(-1);
    stepLeadDistance(0);
    stepLeadDistance(1);
    const lastSnap = Cluster.getLastSnapshot();
    if (lastSnap) drawScene(lastSnap);
    window.requestAnimationFrame(animateScene);
  }

  Cluster.scene = {
    loadSprites() {
      loadSprite(vehicleSprites.ego);
      loadSprite(vehicleSprites.traffic);
    },
    // Take the per-lane lead distances (m) from a snapshot.
    updateLeadTargets,
    resize() { resizeCanvas(canvas, sceneCtx); },
    start() { window.requestAnimationFrame(animateScene); },
  };
})(window.Cluster);
