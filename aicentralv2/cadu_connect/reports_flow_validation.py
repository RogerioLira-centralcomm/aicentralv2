"""Publication checks for the authored journey; draft saving stays permissive.

Kept free of package imports: parity tests load this file on its own.
"""

MEASURED = {'page', 'form', 'event', 'conversion', 'whatsapp', 'error'}
NODE_STATUSES = ('planned', 'in_production', 'ready', 'live')


def has_real_path(node):
    path = node.get('path')
    return isinstance(path, str) and path.startswith('/') and not path.startswith('//')


def target_host(node):
    """Destination domain of an exit step: a click from any page of the site to this host (no www)."""
    host = node.get('target_host') if isinstance(node, dict) else None
    host = host.strip().lower().rstrip('.') if isinstance(host, str) else ''
    return host[4:] if host.startswith('www.') else host


def is_outbound(node):
    """An exit step is measured by the click that leaves for its domain, so it needs no path of its own."""
    return isinstance(node, dict) and node.get('type') in ('event', 'conversion') and bool(target_host(node))


def node_status(node):
    """A step can exist in the plan before its page does; only ready/live steps are measured.

    Planning is an explicit choice: a step without a status and without a real URL is
    "ready" with a missing address, so publication still asks for it.
    """
    status = node.get('status')
    if status in NODE_STATUSES:
        return status
    if node.get('type') not in MEASURED or has_real_path(node) or is_outbound(node):
        return 'live'
    return 'ready'


def is_measured(node):
    return (isinstance(node, dict) and node.get('type') in MEASURED
            and node_status(node) in ('ready', 'live') and (has_real_path(node) or is_outbound(node)))
PAGE_TYPES = {'page', 'form', 'conversion', 'error'}
# A flow follows a few pages that matter; the explorer is where the rest of the site lives.
FLOW_GOALS = ('conversion', 'time', 'reach', 'navigation')
MAX_FLOW_PAGES = 20
# Flows assembled automatically (discovery, blueprint) start small; people add the rest up to MAX_FLOW_PAGES.
SUGGESTED_FLOW_PAGES = 6
DETAILS = {
    'no_conversion': ('Sem conversão definida, não será possível medir a conclusão desta jornada.', 'add_conversion'),
    'unmapped_page': ('O nó não poderá ser associado a uma página ou evento recebido.', 'configure_url'),
    'unmapped_event': ('A Super Tag não conseguirá associar este evento ao nó.', 'configure_event'),
    'duplicate_page': ('A mesma visita pode ser atribuída ao nó errado.', 'review_duplicate'),
    'orphan': ('Este nó não participa de um caminho planejado.', 'connect_node'),
    'intent_without_goal': ('Não há caminho deste nó até uma conversão definida.', 'connect_to_conversion'),
    'unconfirmed_goal': ('O objetivo sugerido ainda não foi revisado.', 'confirm_goal'),
    'cycle_without_condition': ('A jornada pode ficar ambígua neste Retorno.', 'review_return'),
    'too_many_pages': ('Com muitas páginas o fluxo deixa de mostrar o caminho principal.', 'reduce_pages'),
    'planned_step': ('Este passo fica fora da medição até ter uma página no ar.', 'link_page'),
    'planned_conversion': ('A medição não registrará conclusões enquanto a conversão estiver planejada.', 'link_page'),
    'duplicate_source_utm': ('As visitas das duas origens chegam iguais e não poderão ser separadas nos relatórios.', 'set_utm_campaign'),
    'duplicate_search_engine': ('O mesmo buscador em duas origens divide as visitas de forma arbitrária.', 'choose_search_engines'),
}


def is_search_source(node):
    return node.get('type') == 'source' and (node.get('kind') == 'traffic.organic_search' or node.get('source') == 'organic')


def source_traffic_key(node):
    """What the Super Tag can tell apart: UTM source, UTM campaign and the linked client campaign."""
    utm = (node.get('media') or {}).get('utm') or {}
    source = utm.get('source') or node.get('source') or str(node.get('kind') or '').partition('.')[2]
    return (str(source).lower(), str(utm.get('campaign') or '').lower(), str(node.get('campaign_id') or ''))


def search_engines_of(node):
    """Engines a search origin covers; an origin without a choice covers every engine."""
    engines = node.get('search_engines')
    return set(engines) if isinstance(engines, list) and engines else {'*'}


def validate_flow_config(config, allowed_host=''):
    nodes = config.get('nodes') or []
    edges = config.get('edges') or []
    issues = []
    by_id = {node['id']: node for node in nodes}
    outgoing = {node['id']: [] for node in nodes}
    incoming = {node['id']: [] for node in nodes}
    page_paths = set()
    source_keys = set()
    search_engines = set()
    for edge in edges:
        if edge.get('from') in outgoing and edge.get('to') in incoming:
            outgoing[edge['from']].append(edge['to'])
            incoming[edge['to']].append(edge['from'])
    # Institutional sites are read by engagement (time, depth, exits); a conversion is optional there.
    # A saved goal wins; older institutional sites read as navigation, everything else as conversion.
    goal = config.get('goal') if config.get('goal') in FLOW_GOALS else ('navigation' if config.get('site_kind') == 'institucional' else 'conversion')
    engagement = goal != 'conversion'
    conversions = [node for node in nodes if node.get('type') == 'conversion']
    if not engagement and not conversions:
        issues.append({'severity': 'error', 'code': 'no_conversion',
                       'message': 'Defina um nó de Conversão antes de publicar.'})
    elif (not engagement and any(is_measured(node) for node in nodes)
          and all(node_status(node) in ('planned', 'in_production') for node in conversions)):
        issues.append({'severity': 'warning', 'code': 'planned_conversion',
                       'message': 'Todas as conversões estão planejadas; a medição não registrará conclusões.'})
    for node in nodes:
        node_id = node['id']
        planned = node.get('type') in MEASURED and node_status(node) in ('planned', 'in_production')
        if planned:
            issues.append({'severity': 'info', 'code': 'planned_step', 'node_id': node_id,
                           'message': f"{node.get('title') or 'Um passo'} está planejado e ainda não é medido."})
        elif node.get('type') in MEASURED and not has_real_path(node) and not is_outbound(node):
            issues.append({'severity': 'error', 'code': 'unmapped_page', 'node_id': node_id,
                           'message': f"Configure a URL real de {node.get('title') or 'um nó'} ou marque o passo como Planejado."})
        if not planned and node.get('type') == 'event' and not is_outbound(node) and (not node.get('event_name') or node.get('placeholder') is True):
            issues.append({'severity': 'error', 'code': 'unmapped_event', 'node_id': node_id,
                           'message': f"Configure o nome do evento de {node.get('title') or 'um nó'}."})
        if node.get('type') == 'page' and is_measured(node):
            key = (node.get('host') or allowed_host, node['path'])
            if key in page_paths:
                issues.append({'severity': 'error', 'code': 'duplicate_page', 'node_id': node_id,
                               'message': f"A URL {node['path']} já está em outra página do fluxo."})
            page_paths.add(key)
        if is_search_source(node):
            engines = search_engines_of(node)
            if engines & search_engines or (search_engines and '*' in engines) or '*' in search_engines:
                issues.append({'severity': 'error', 'code': 'duplicate_search_engine', 'node_id': node_id,
                               'message': f"{node.get('title') or 'Esta busca'} repete um buscador de outra origem de busca."})
            search_engines |= engines
        elif node.get('type') == 'source':
            key = source_traffic_key(node)
            if key in source_keys:
                issues.append({'severity': 'error', 'code': 'duplicate_source_utm', 'node_id': node_id,
                               'message': f"{node.get('title') or 'Esta origem'} repete a origem e a campanha UTM de outra origem; defina uma utm_campaign própria."})
            source_keys.add(key)
        if node.get('type') != 'note' and len(nodes) > 1 and not incoming[node_id] and not outgoing[node_id]:
            issues.append({'severity': 'warning', 'code': 'orphan', 'node_id': node_id,
                           'message': f"{node.get('title') or 'Um nó'} está sem conexões."})
    goals={node['id'] for node in nodes if node.get('type')=='conversion'}
    reachable=set(goals)
    changed=True
    while changed:
        before=len(reachable)
        for edge in edges:
            if edge.get('to') in reachable:reachable.add(edge.get('from'))
        changed=len(reachable)!=before
    for node in nodes:
        if not engagement and (node.get('stage')=='intent' or node.get('type') in ('form','whatsapp')) and node['id'] not in reachable:
            issues.append({'severity':'error','code':'intent_without_goal','node_id':node['id'],'message':f"Conecte {node.get('title') or 'o nó de Intenção'} a um nó de Conversão."})
    # A group of similar pages reads as one step.
    pages = len({node.get('groupId') or node['id'] for node in nodes if node.get('type') in PAGE_TYPES})
    if pages > MAX_FLOW_PAGES:
        issues.append({'severity': 'warning', 'code': 'too_many_pages',
                       'message': f'O fluxo tem {pages} páginas; mantenha até {MAX_FLOW_PAGES} no caminho principal.'})
    if any(n.get('origin')=='blueprint' for n in nodes) and config.get('blueprintGoalConfirmed') is not True:
        issues.append({'severity':'error','code':'unconfirmed_goal','message':'Confirme o objetivo da montagem antes de publicar.'})
    stack, visited = [], set()
    unsafe_cycle = False
    unsafe_edge_id = None

    def walk(node_id, edge_id=None):
        nonlocal unsafe_cycle, unsafe_edge_id
        if node_id in stack:
            cycle_nodes = stack[stack.index(node_id):]
            if not any(by_id[item].get('type') == 'condition' for item in cycle_nodes):
                unsafe_cycle = True
                unsafe_edge_id = unsafe_edge_id or edge_id
            return
        if node_id in visited:
            return
        stack.append(node_id)
        for edge in edges:
            if edge.get('from') == node_id and edge.get('to') in by_id:
                walk(edge['to'], edge.get('id'))
        stack.pop()
        visited.add(node_id)

    for node_id in by_id:
        walk(node_id)
    if unsafe_cycle:
        issues.append({'severity': 'error', 'code': 'cycle_without_condition', 'edge_id': unsafe_edge_id,
                       'message': 'Há um Retorno sem nó de condição. Revise as conexões.'})
    return [{**issue, 'consequence': DETAILS[issue['code']][0], 'action': DETAILS[issue['code']][1]}
            for issue in issues]
