import React, {useState} from 'react';
import {Button, Dialog, DialogTrigger, Popover} from 'react-aria-components';
import {Check, ChevronDown, SearchLg} from '@untitledui/icons';

const initials = name => String(name || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join('').toUpperCase();
// A linked brand's logo replaces the initials; a logo that fails to load falls back to them.
function Badge({name, logo}) {
  const [broken, setBroken] = useState('');
  if (logo && broken !== logo) return <span aria-hidden="true" className="rs-picker__avatar has-logo"><img src={logo} alt="" referrerPolicy="no-referrer" onError={() => setBroken(logo)}/></span>;
  return <span aria-hidden="true" className="rs-picker__avatar">{initials(name)}</span>;
}

/**
 * Friendly chooser: avatar, name and a search box once the list grows. `items` are {id, name, logo, group, plain}:
 * a new `group` starts under a small title, and a `plain` one has no avatar.
 */
export function EntityPicker({label, value, items, onChange, onOpen, searchAfter = 6, placement = 'bottom end', block = false, compact = false}) {
  const [query, setQuery] = useState('');
  const needle = query.trim().toLowerCase();
  const shown = items.filter(item => !needle || `${item.name} ${item.group || ''}`.toLowerCase().includes(needle));
  const current = items.find(item => String(item.id) === String(value)) || items[0];
  return <DialogTrigger onOpenChange={open => {if (open) onOpen?.(); else setQuery('');}}>
    <Button className={`rs-picker__trigger${block ? ' is-block' : ''}${compact ? ' is-compact' : ''}`} aria-label={`${label}: ${current?.name || ''}`}>
      {(!current?.plain || compact) && <Badge name={current?.name} logo={current?.logo}/>}
      <span className="rs-picker__name">{current?.name || label}</span>
      <ChevronDown size={16} aria-hidden="true"/>
    </Button>
    <Popover placement={placement} className="rs-picker__popover">
      <Dialog aria-label={label} className="rs-picker__dialog">
        {({close}) => <>
          {items.length > searchAfter && <label className="rs-picker__search"><SearchLg size={16} aria-hidden="true"/>
            <input type="search" autoFocus placeholder={`Buscar ${label.toLowerCase()}`} aria-label={`Buscar ${label.toLowerCase()}`} value={query} onChange={event => setQuery(event.target.value)}/></label>}
          <ul role="listbox" aria-label={label} className="rs-picker__list">
            {shown.map((item, index) => {
              const selected = String(item.id) === String(value);
              return <React.Fragment key={item.id}>
                {item.group && item.group !== shown[index - 1]?.group && <li role="presentation" className="rs-picker__group">{item.group}</li>}
                <li role="option" aria-selected={selected}>
                  <button type="button" className={selected ? 'is-selected' : undefined} onClick={() => {onChange(String(item.id)); close();}}>
                    {!item.plain && <Badge name={item.name} logo={item.logo}/>}
                    <span className="rs-picker__text"><strong>{item.name}</strong></span>
                    {selected && <Check size={16} aria-hidden="true"/>}
                  </button>
                </li>
              </React.Fragment>;
            })}
            {needle && !shown.length && <li className="rs-picker__empty">Nenhum resultado</li>}
          </ul>
        </>}
      </Dialog>
    </Popover>
  </DialogTrigger>;
}
