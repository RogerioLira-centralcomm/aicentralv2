// Words of the access screens per product. The server sends bootstrap.product ('centralx' on the internal
// CentralX host, otherwise 'cadu'); nothing on a CentralX screen may say "Cadu".
const COPY = {
  cadu: {
    loginTitle: 'Entre na Super Tag',
    loginDescription: 'Veja quem está no seu site, de onde veio e o que converteu.',
    loginDivider: 'ou entre com email',
    transitionTitle: 'Entrando na Super Tag',
    transitionText: 'Abrindo sua página…',
    forgotDescription: 'Informe seu email e enviaremos um link para redefinir sua senha.',
    forgotLabel: 'Email de trabalho',
    forgotPlaceholder: 'nome@empresa.com',
  },
  centralx: {
    loginTitle: 'Acesse o CentralX',
    loginDescription: 'Use seu acesso @centralcomm.media para entrar.',
    loginDivider: 'ou entre com seu usuário',
    transitionTitle: 'Entrando no CentralX',
    transitionText: 'Preparando seu ambiente…',
    forgotDescription: 'Informe seu email @centralcomm.media e enviaremos um link para redefinir sua senha.',
    forgotLabel: 'Email corporativo',
    forgotPlaceholder: 'nome@centralcomm.media',
  },
};

export const copyFor = bootstrap => COPY[bootstrap?.product] || COPY.cadu;
