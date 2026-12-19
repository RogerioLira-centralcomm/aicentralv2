// What the person did on each page, for the history and the 3D replay: the Super Tag scroll depth and the last
// thing clicked when the tag saw them; the next step's name when it did not.
const targets = {
  submit: "Enviar formulário",
  contact: "Contato",
  conversion: "Concluir",
  registration: "Inscrever-se",
  chat: "WhatsApp",
  purchase: "Confirmar compra",
  checkout: "Ir para o checkout",
  remove: "Remover do carrinho",
  cart: "Adicionar ao carrinho",
  form: "Abrir formulário",
};
export function sessionSteps(s, position) {
  const events = [
    ...s.events,
    ...s.outcomes.filter(
      (o) => !s.events.some((e) => e.node.id === o.node.id && e.at === o.at),
    ),
  ].sort((a, b) => a.at - b.at);
  return events
    .filter((e) => e.at <= position)
    .map((e, i) => {
      const next = events[i + 1];
      const duration = Math.min(position, next?.at ?? position) - e.at;
      const outcome = s.outcomes.find(
        (o) => o.at === e.at && o.node.id === e.node.id,
      )?.node;
      const page = e.node.type === "Página";
      return {
        ...e,
        outcome,
        page,
        duration,
        depth: page ? (e.scroll ?? 0) : 0,
        click:
          page && next?.at <= position
            ? (e.clicks?.at(-1) ?? targets[next.node.id] ?? next.node.name)
            : null,
      };
    });
}
