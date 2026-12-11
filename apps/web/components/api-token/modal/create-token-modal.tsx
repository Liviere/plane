/**
 * Copyright (c) 2023-present Plane Software, Inc. and contributors
 * SPDX-License-Identifier: AGPL-3.0-only
 * See the LICENSE file for details.
 */

import { useState } from "react";
import { mutate } from "swr";
// plane imports
import { Dialog, DialogContent } from "@makeplane/propel/components/dialog";
import { setToast } from "@plane/blocks/toast";
import type { IApiToken } from "@plane/types";
import { renderFormattedDate, csvDownload } from "@plane/utils";
// constants
import { API_TOKENS_LIST } from "@plane/constants";
// local imports
import { CreateApiTokenForm } from "./form";
import { GeneratedTokenDetails } from "./generated-token-details";
// Liviere/plane fork: keys are created through the fork's endpoint, which also stores the scope
import { apiTokenScopesService } from "@/liviere/api-token-scopes/api-token-scopes.service";
import { refreshApiTokenScopes } from "@/liviere/api-token-scopes/use-token-scopes";

type Props = {
  isOpen: boolean;
  onClose: () => void;
};

export function CreateApiTokenModal(props: Props) {
  const { isOpen, onClose } = props;
  // states
  const [neverExpires, setNeverExpires] = useState<boolean>(false);
  const [generatedToken, setGeneratedToken] = useState<IApiToken | null | undefined>(null);

  const handleClose = () => {
    onClose();

    setTimeout(() => {
      setNeverExpires(false);
      setGeneratedToken(null);
    }, 350);
  };

  const downloadSecretKey = (data: IApiToken) => {
    const csvData = {
      Title: data.label,
      Description: data.description,
      Expiry: data.expired_at ? (renderFormattedDate(data.expired_at)?.replace(",", " ") ?? "") : "Never expires",
      "Secret key": data.token ?? "",
    };

    csvDownload(csvData, `secret-key-${Date.now()}`);
  };

  const handleCreateToken = async (data: Partial<IApiToken>) => {
    // make the request to generate the token
    await apiTokenScopesService // Liviere/plane fork (upstream: new APITokenService() from @plane/services)
      .create(data)
      .then((res) => {
        void refreshApiTokenScopes(); // Liviere/plane fork
        setGeneratedToken(res);
        downloadSecretKey(res);

        mutate<IApiToken[]>(
          API_TOKENS_LIST,
          (prevData) => {
            if (!prevData) return;

            return [res, ...prevData];
          },
          false
        );
      })
      .catch((err) => {
        setToast({
          type: "error",
          title: "Error!",
          message: err.message || err.detail,
        });

        throw err;
      });
  };

  return (
    /* Dismissed only through its own buttons, matching the modal it replaces, whose `handleClose`
       was a no-op. */
    <Dialog open={isOpen} disablePointerDismissal onOpenChange={() => {}}>
      <DialogContent size="md">
        {generatedToken ? (
          <GeneratedTokenDetails handleClose={handleClose} tokenDetails={generatedToken} />
        ) : (
          <CreateApiTokenForm
            handleClose={handleClose}
            neverExpires={neverExpires}
            toggleNeverExpires={() => setNeverExpires((prevData) => !prevData)}
            onSubmit={handleCreateToken}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}
