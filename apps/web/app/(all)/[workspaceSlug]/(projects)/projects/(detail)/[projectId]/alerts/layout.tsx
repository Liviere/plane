/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

// Liviere/plane fork: alerts (liviere/alerts), registered in app/routes/extended.ts.

import { Outlet } from "react-router";
import { AppHeader } from "@/components/core/app-header";
import { ContentWrapper } from "@/components/core/content-wrapper";
import { ProjectAlertsHeader } from "@/liviere/alerts/alerts-header";

export default function ProjectAlertsLayout() {
  return (
    <>
      <AppHeader header={<ProjectAlertsHeader />} />
      <ContentWrapper>
        <Outlet />
      </ContentWrapper>
    </>
  );
}
