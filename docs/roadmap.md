# OpsDesk Platform — roadmap

Este roadmap organiza a implementação em entregas verificáveis. Uma etapa só avança quando seus critérios de aceitação forem demonstrados e suas dependências estiverem atendidas. Os critérios descrevem trabalho futuro; não afirmam que algo já foi implementado ou testado.

## Visão das dependências

```text
1 Fundação
  └─ 2 Persistência e migrations
      ├─ 3 Users e Auth
      │   └─ 4 Incidents
      └───────────────┘
          └─ 5 Docker, Compose e CI
              ├─ 6 Linux e Ansible
              └─ 7 Observabilidade
                  └─ 8 Kubernetes com k3d
                      └─ 9 Terraform e Cloud
```

As entregas 6 e 7 dependem do ambiente containerizado e de uma aplicação operável. A entrada em Kubernetes depende do gate específico abaixo; Cloud depende do aprendizado e validação local com Kubernetes e de uma decisão explícita de provedor e custo.

## Entrega 1 — Fundação

**Escopo:** estrutura modular, configuração validada, aplicação FastAPI e endpoints liveness/readiness.

**Aceitação:**

- A aplicação inicia com configuração válida e falha claramente se uma configuração obrigatória estiver ausente ou inválida.
- Liveness indica que o processo está vivo.
- Readiness representa disponibilidade das dependências necessárias quando elas forem introduzidas.
- Rotas iniciais ficam sob `/api/v1`.

**Avanço:** estrutura, configuração e contratos de health revisados.

## Entrega 2 — Persistência e migrations

**Dependência:** Entrega 1.

**Escopo:** PostgreSQL, SQLAlchemy, pool explícito, modelos iniciais e Alembic.

**Aceitação:**

- Uma migration cria o schema a partir de banco vazio.
- Upgrade entre revisões funciona; downgrade é validado quando seguro.
- Testes de integração usam PostgreSQL isolado.
- API não cria ou modifica schema implicitamente na inicialização.
- Pool e ciclo de vida das sessões seguem a arquitetura.

**Avanço:** migrations e persistência revisadas em ambiente local reproduzível.

## Entrega 3 — Users e Auth

**Dependência:** Entrega 2.

**Escopo da entrega:** usuários, autenticação, tokens e autorização. O trabalho será concluído em etapas para manter o schema revisável antes dos fluxos de autenticação.

### Etapa 1 — Models e schema inicial — Concluída

**Implementado:** Models `User`, `AuthSession` e `AuthRefreshToken`, schemas Pydantic iniciais de Users, metadata declarativa e migration `0002_users_auth`.

**Validação:** imports e mappers; metadata, constraints, índices, relacionamentos e defaults; SQL offline; ciclo PostgreSQL 16 de upgrade para head, downgrade para `0001_empty_baseline` e novo upgrade; testes automatizados e verificações de compilação/diff.

### Etapa 2 — Argon2id e benchmark — Concluída

**Implementado:** biblioteca `argon2-cffi`, benchmark reproduzível com entrada sintética, serviço isolado de hash/verificação/recalibração, configuração validada e testes funcionais. Defaults calibrados localmente: 32.768 KiB, tempo 2, paralelismo 1, hash 32 bytes e salt 16 bytes. Resultados e metodologia estão no ADR-005 em `decisions.md`.

**Validação:** benchmark executado no ambiente local com 6 combinações, aquecimento e 10 repetições. A suíte completa passou com **34 testes aprovados, nenhum falho ou ignorado**, incluindo `test_postgres_users_auth_migration_lifecycle` em PostgreSQL 16 temporário, isolado e sem volume persistente. Os doubles de dependência nos testes de health usam provedores assíncronos para evitar bloqueio de threadpool no `ASGITransport` deste ambiente.

### Etapa 3 — Fluxos de Users e Auth — Concluída

**Escopo global:** provisionamento controlado, login, access JWT, refresh rotativo, logout e autorização inicial.

**Subetapa JWT — Concluída:** adicionada emissão e validação criptográfica/estrutural de access JWT HS256 com PyJWT 2.15.1. O token tem claims `sub`, `iss`, `aud`, `iat`, `exp`, `jti` e `sid`; validade configurável com padrão de 15 minutos. Chave externa obrigatória de pelo menos 256 bits. Testes cobrem claims, algoritmo, assinatura, expiração e configuração. Isso não conclui os fluxos de login/refresh/logout/autorização.

**Subetapa de autenticação com estado persistido — Concluída:** a dependência FastAPI valida Bearer JWT, busca usuário ativo e sessão não revogada no PostgreSQL e confirma a associação `sub`/`sid` numa consulta assíncrona. `GET /api/v1/auth/me` retorna `UserRead`; credenciais rejeitadas recebem 401 genérico. Testes unitários e de integração exercitam falhas de identidade e indisponibilidade do banco.

**Subetapa de login — Concluída:** `POST /api/v1/auth/login` verifica credenciais com Argon2id, atualiza hash obsoleto com condição concorrente, persiste `AuthSession` e retorna access JWT HS256 Bearer com duração e dados públicos do usuário. Erros de credencial são genéricos, validação de request não reflete senha e o token só é retornado após commit. Testes PostgreSQL verificam sessão, claims, `/auth/me`, credenciais inválidas, rehash e falha de persistência.

**Subetapa de refresh rotativo — Implementada e validada:** login entrega o refresh inicial; `POST /api/v1/auth/refresh` troca token opaco de uso único por par novo. A tabela existente persiste apenas SHA-256, com expiração de sete dias e associação à `AuthSession`. Reuso revoga sessão e cadeia. PostgreSQL real valida fluxo positivo, estados inválidos, falhas de INSERT/commit/emissão, erro operacional de consulta e duas chamadas concorrentes; no caso concorrente, uma rotação responde sucesso e a segunda detecta reuso e revoga a família inteira, inclusive a sessão da primeira resposta.

**Subetapa de logout — Implementada e validada:** `POST /api/v1/auth/logout` usa identidade e sessão da dependência existente, retorna 204 após revogar sessão e refresh tokens na mesma transação. Locks seguem a ordem sessão → tokens, igual ao refresh. PostgreSQL real valida logout repetido, falhas de UPDATE/commit, dois logouts simultâneos e as duas ordens de corrida entre refresh e logout. O commit de logout invalida access tokens emitidos anteriormente.

**Subetapa de RBAC e bootstrap administrativo — Implementada e validada:** a dependência `require_roles` reutiliza `get_authenticated_identity`, lê `admin`/`user` do PostgreSQL e nega por padrão com 403. Nenhum endpoint administrativo de negócio existe ainda, então nenhum endpoint de produção recebeu privilégio artificial; o guard foi demonstrado em rota exclusiva de teste. `opsdesk-admin provision-first-admin` usa prompt oculto, Argon2id e advisory lock transacional; exige tabela `users` vazia, não promove contas e serializa tentativas concorrentes. PostgreSQL real confirmou apenas um admin na corrida, rollback de INSERT, hash e papel persistidos, normalização e papéis lidos novamente a cada requisição.

**Validação da Etapa 3:** suíte completa com PostgreSQL real: 103 testes aprovados, nenhum ignorado; `pip check`, compileall e `git diff --check` aprovados.

**Limites ainda pendentes:** endpoints administrativos de negócio e matriz de autorização por recurso, a definir junto das operações de Users/Incidents. O bootstrap não guarda marcador histórico depois que todas as contas forem removidas; nesse estado vazio, o operador pode executar novamente o comando. O transporte final de tokens para cliente web também permanece pendente.

**Aceitação:**

- Login válido emite access e refresh; credencial inválida recebe resposta genérica.
- Tokens expirados, adulterados, com algoritmo ou claims inválidos são rejeitados.
- Refresh rotaciona o token e invalida o anterior; reutilização revoga a sessão e a família de refresh tokens.
- Usuário desabilitado e sessão revogada não autenticam nem renovam.
- Dependência RBAC permite apenas papéis persistidos válidos e retorna 403 para papel não autorizado.
- Bootstrap administrativo não aceita role no payload, não promove conta existente e permite somente um provisionamento enquanto users estiver vazia.
- Testes cobrem limites de acesso e falhas de autenticação.
- Logs não contêm senhas, hashes, tokens ou cabeçalhos de autorização.

**Avanço:** controles de autenticação e autorização aprovados nos testes.

## Entrega 4 — Incidents

**Dependências:** Entregas 2 e 3.

**Escopo:** criação, consulta, atribuição simples, estados e linha do tempo.

**Aceitação:**

- Usuário autorizado cria e consulta incidentes.
- Todas as transições permitidas funcionam.
- Cada transição bloqueada responde com erro apropriado e não altera estado.
- Resolução exige descrição.
- Eventos guardam ator, horário e estado anterior/novo quando aplicável.

**Avanço:** fluxo completo testado e modelo de incidentes revisado.

## Entrega 5 — Docker, Compose e CI

**Dependências:** Entregas 1 a 4.

**Escopo:** imagem Docker, Compose local, workflow GitHub Actions, testes e Trivy.

**Aceitação:**

- Compose inicia API e PostgreSQL em ambiente local documentado.
- Volume nomeado preserva os dados após recriação do container.
- Migrations são etapa explícita e controlada.
- Build reproduzível não contém credenciais nem arquivos locais sensíveis.
- CI executa validações definidas, testes e build.
- Trivy analisa imagem ou filesystem; vulnerabilidades acima do limite de severidade acordado bloqueiam o pipeline.

**Avanço:** ambiente pode ser recriado e validado a partir de instruções documentadas.

## Entrega 6 — Operação Linux e Ansible

**Dependência:** Entrega 5.

**Escopo:** scripts operacionais, procedimentos e automação idempotente pertinente ao laboratório.

**Aceitação:**

- Procedimentos documentam pré-requisitos, execução e falhas comuns.
- Scripts validam argumentos e falham explicitamente em erros.
- Playbooks podem ser executados novamente sem mudanças inesperadas.
- Operações potencialmente destrutivas exigem intenção explícita.

**Avanço:** execução repetida e recuperação de falhas comuns demonstradas.

## Entrega 7 — Observabilidade

**Dependência:** Entrega 5; pode evoluir em paralelo com a Entrega 6.

**Escopo:** Prometheus, Grafana, Loki, OpenTelemetry e Jaeger.

**Aceitação:**

- Métricas da aplicação e runtime são coletadas.
- Logs estruturados podem ser consultados e não contêm credenciais ou tokens.
- Uma requisição gera trace correlacionável entre API e banco.
- Dashboard mostra saúde e latência com propósito operacional definido.
- Alerta de indisponibilidade é exercitado em laboratório.

**Avanço:** falha controlada pode ser identificada usando métricas, logs e traces.

## Gate obrigatório para Kubernetes

Antes da Entrega 8, todos os critérios abaixo devem ser atendidos:

1. Imagem Docker reproduzível, sem credenciais ou arquivos locais sensíveis.
2. Configuração por ambiente, validação na inicialização e encerramento gracioso.
3. Liveness e readiness implementados; readiness verifica dependências sem causar cascata de falhas.
4. Migrations executadas de forma controlada, fora da inicialização concorrente das réplicas.
5. Testes unitários e de integração aprovados em CI, incluindo autenticação, permissões e transições de incidentes.
6. PostgreSQL persistente no laboratório Kubernetes e backup/restore documentados.
7. Requests/limits iniciais, probes e execução do container sem privilégios definidos.
8. Secrets ausentes dos manifests versionados e configuração documentada sem valores reais.
9. Logs estruturados em stdout/stderr sem dados sensíveis.
10. Deploy, execução de migrations, rollback de aplicação e recuperação do banco documentados.

Se algum critério falhar, a entrega permanece em preparação e o item pendente deve ser resolvido antes de avançar.

## Entrega 8 — Kubernetes com k3d

**Dependências:** Entregas 5 e 7 e aprovação de todos os critérios do gate.

**Escopo:** manifests para API e PostgreSQL no laboratório local, probes, recursos, configuração e operação.

**Aceitação:**

- Critérios do gate Kubernetes continuam atendidos no cluster local.
- API passa pelas probes e usa configuração/Secrets sem valores sensíveis versionados.
- Requests e limits estão definidos e documentados.
- Deploy e rollback de uma versão da aplicação são demonstrados.
- Persistência do banco é validada após reinício do pod.
- Backup e restore são demonstrados ou registrados como procedimento testado.

**Avanço:** operação local e recuperação documentadas e reproduzíveis.

## Entrega 9 — Terraform e Cloud

**Dependência:** Entrega 8 e escolha explícita do provedor entre DigitalOcean e AWS.

**Escopo:** provisionamento Terraform, implantação e controles de custo.

**Aceitação:**

- `terraform plan` é revisado antes de qualquer aplicação.
- Custos, recursos provisionados e procedimento de desligamento são documentados.
- Credenciais não estão no repositório.
- Estado Terraform tem proteção e acesso definidos.
- Deploy e destruição são feitos somente após autorização específica.
- Não há recursos provisionados sem necessidade operacional ou de estudo.

**Avanço/conclusão:** infraestrutura, custos e recuperação são compreendidos e documentados; qualquer execução que gere custo requer autorização própria.

## Critério geral de conclusão de entrega

Cada entrega deve ter implementação concluída, critérios demonstrados, documentação atualizada e limitações registradas. Planejamento ou comandos executados sem evidência não contam como validação.
