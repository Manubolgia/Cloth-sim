// Measurement-driven parametric pant block (PLAN Phase 4).
// Generates front-leg, back-leg and waistband panels plus the seams that
// stitch them into a tube, from a handful of body measurements (millimetres).
//
// This is a deliberately simple drafting block — enough to get a real pant
// shape onto the avatar and start the fit loop. Refine outlines in the editor.

import type { Panel, Seam, Vec2 } from '../contract';

export interface BodyMeasurements {
  waist_mm: number; // waist circumference
  hip_mm: number; // hip circumference
  thigh_mm: number; // thigh circumference
  outseam_mm: number; // waist to ankle, outside leg
  inseam_mm: number; // crotch to ankle
  rise_mm: number; // waist to crotch (front)
  ankle_mm: number; // ankle circumference (opening)
  ease_mm?: number; // wearing ease added to girths
}

export interface PantBlock {
  panels: Panel[];
  seams: Seam[];
}

export function draftPantBlock(m: BodyMeasurements): PantBlock {
  const ease = m.ease_mm ?? 40;
  const quarterHip = (m.hip_mm + ease) / 4;
  const quarterWaist = (m.waist_mm + ease) / 4;
  const quarterThigh = (m.thigh_mm + ease) / 4;
  const quarterAnkle = (m.ankle_mm + ease) / 4;
  const legLen = m.inseam_mm;
  const rise = m.rise_mm;

  // FRONT panel — slightly narrower at the crotch than the back.
  const front: Vec2[] = [
    [0, 0], // waist inner (centre front)
    [quarterWaist, 0], // waist outer (side seam top)
    [quarterHip, -rise * 0.5], // hip outer
    [quarterThigh, -rise], // thigh outer / crotch level
    [quarterAnkle, -rise - legLen], // ankle outer
    [quarterAnkle * 0.4, -rise - legLen], // ankle inner
    [quarterThigh * 0.45, -rise], // crotch point (front, shallow)
  ];

  // BACK panel — deeper crotch curve, a touch wider for seat room.
  const back: Vec2[] = [
    [0, 0],
    [quarterWaist * 1.05, 0],
    [quarterHip * 1.05, -rise * 0.5],
    [quarterThigh * 1.1, -rise],
    [quarterAnkle * 1.05, -rise - legLen],
    [quarterAnkle * 0.42, -rise - legLen],
    [quarterThigh * 0.55, -rise * 1.05], // deeper back crotch
  ];

  // WAISTBAND — a long rectangle, height 40mm, length = waist + ease.
  const wbLen = m.waist_mm + ease;
  const waistband: Vec2[] = [
    [0, 0],
    [wbLen, 0],
    [wbLen, 40],
    [0, 40],
  ];

  const panels: Panel[] = [
    {
      id: 'front_right',
      outline_mm: front,
      location: [0.0, 0.14, 0.0],
      rotation_euler: [0, 0, 0],
      pre_bend: 0.16,
      pin_group: [], // pinned via the waistband seam, not directly
    },
    {
      id: 'back_right',
      outline_mm: back,
      location: [0.0, -0.14, 0.0],
      rotation_euler: [0, 0, Math.PI],
      pre_bend: 0.16,
      pin_group: [],
    },
    {
      id: 'waistband',
      outline_mm: waistband,
      location: [0.0, 0.0, rise / 1000 + 0.02],
      rotation_euler: [0, 0, 0],
      pre_bend: (m.waist_mm + ease) / (2 * Math.PI) / 1000,
      pin_group: [2, 3], // top edge of the band pins to the body
    },
  ];

  // Seams: side seam (outer), inseam (inner), and waistband to leg tops.
  const seams: Seam[] = [
    // side seam: front outer edge (1->4) to back outer edge (1->4)
    { panel_a: 'front_right', edge_a: [1, 4], panel_b: 'back_right', edge_b: [1, 4], flip: true },
    // inseam: front inner (5->6) to back inner (5->6)
    { panel_a: 'front_right', edge_a: [5, 6], panel_b: 'back_right', edge_b: [5, 6], flip: true },
    // waistband bottom (0->1) to front waist (0->1)
    { panel_a: 'waistband', edge_a: [0, 1], panel_b: 'front_right', edge_b: [0, 1], flip: false },
  ];

  return { panels, seams };
}

export const DEFAULT_MEASUREMENTS: BodyMeasurements = {
  waist_mm: 820,
  hip_mm: 1000,
  thigh_mm: 580,
  outseam_mm: 1050,
  inseam_mm: 780,
  rise_mm: 270,
  ankle_mm: 380,
  ease_mm: 40,
};
