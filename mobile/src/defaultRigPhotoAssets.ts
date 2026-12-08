// Wrapper so call sites never import the impl (or the unlicensed PNGs) directly.
import { sources as impl } from "./defaultRigPhotoAssets.impl";
import type { DefaultPhotoSlot } from "./defaultRigPhoto";

export const defaultRigPhotoSources: Record<DefaultPhotoSlot, number> | null = impl;
