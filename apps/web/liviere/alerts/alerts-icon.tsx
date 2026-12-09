/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: icon of the "Alerts" feature, a bell with an exclamation mark.

import type { ISvgIcons } from "@plane/blocks/icons";

export function AlertsIcon(props: ISvgIcons) {
  const { className = "", ...rest } = props;
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
      {...rest}
    >
      <path d="M4 11.5V7a4 4 0 0 1 8 0v4.5l1 1H3l1-1Z" />
      <path d="M6.5 14.5h3" />
      <path d="M8 5v2.5" />
      <circle cx={8} cy={9.6} r={0.6} fill="currentColor" stroke="none" />
    </svg>
  );
}
