import React from 'react';
import {Target04} from '@untitledui/icons';
import './remarketing-tag.css';

export const REMARKETING_HINT = 'O link do anúncio diz que é remarketing (origem, meio ou nome da campanha)';

/** Marks a visit, a contact or a campaign that came from a remarketing ad. */
export function RemarketingTag() {
  return <span className="rs-remarketing" title={REMARKETING_HINT}><Target04 size={12} aria-hidden="true"/>Remarketing</span>;
}
