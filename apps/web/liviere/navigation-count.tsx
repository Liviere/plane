/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: the counter next to an item of the project sidebar (hook in
// components/workspace/sidebar/project-navigation.tsx): the brand colour, or the colour the item asks for (alerts:
// the highest open level). The tab navigation only takes text and shows "Alerts (3)" (labelWithCount).

import { Badge } from "@makeplane/propel/components/badge";
import { getNumberCount } from "@plane/utils";

export type TNavigationCountVariant = "info" | "warning" | "danger";

export function LiviereNavigationCount(props: { count: number; variant?: TNavigationCountVariant }) {
  const { count, variant } = props;
  return (
    <span className="ml-auto inline-flex flex-shrink-0 items-center">
      <Badge variant={variant ?? "brand"} size="xs" label={String(getNumberCount(count))} />
    </span>
  );
}
