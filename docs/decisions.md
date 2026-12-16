# OpsDesk Platform — decisões arquiteturais

Este registro documenta decisões aprovadas para orientar a implementação. Decisões pendentes permanecem explicitamente abertas até que haja contexto suficiente para resolvê-las.

## ADR-001 — Monólito modular como arquitetura inicial

**Estado:** Aprovada.

**Decisão:** construir uma única aplicação FastAPI stateless, separada em módulos de domínio.

**Justificativa:** reduz a complexidade operacional inicial e mantém limites de domínio claros para evolução. Stateless permite múltiplas réplicas sem sessão local.

**Alternativas consideradas:**

- **Microsserviços desde o início:** descartados por introduzirem rede entre serviços, deploys independentes, observabilidade distribuída e maior custo operacional antes de haver necessidade comprovada.
- **Aplicação sem separação modular:** descartada por dificultar evolução, testes e localização das regras de negócio.

## ADR-002 — Escopo inicial limitado a Health, Users, Auth e Incidents

**Estado:** Aprovada.

**Decisão:** iniciar com esses quatro módulos. Teams, Services e Audit serão introduzidos quando necessários aos fluxos reais.

**Justificativa:** mantém o primeiro incremento focado no ciclo de incidentes e reduz entidades e relações especulativas.

**Alternativa considerada:** criar todas as entidades desde a primeira migration. Descartada porque cria schema e acoplamentos antes de confirmar os requisitos operacionais.

## ADR-003 — PostgreSQL, SQLAlchemy e Alembic

**Estado:** Aprovada.

**Decisão:** usar PostgreSQL relacional, SQLAlchemy para persistência e pool, e Alembic para mudanças versionadas de schema. A API não cria tabelas implicitamente na inicialização.

**Justificativa:** incidentes, usuários e eventos têm relações e requisitos de integridade transacional. Migrations controladas tornam mudanças revisáveis e reproduzíveis.

**Alternativas consideradas:** banco não relacional ou criação automática do schema pela aplicação. Não escolhidas: o domínio exige integridade relacional e a alteração implícita de schema dificulta controle de deploy e rollback.

## ADR-004 — Ciclo de vida explícito do incidente

**Estado:** Aprovada.

**Decisão:** estados `open`, `in_progress`, `resolved` e `closed`, com transições permitidas e bloqueadas documentadas em `architecture.md`. Cada mudança válida registra evento com ator e horário; resolução exige descrição.

**Justificativa:** evita mudanças de estado inconsistentes e fornece uma linha do tempo mínima para investigação.

**Alternativas consideradas:** permitir qualquer transição ou sobrescrever o estado sem histórico. Descartadas por permitirem encerramento sem resolução documentada e eliminarem rastreabilidade.

## ADR-005 — Argon2id para hashes de senha

**Estado:** Aprovada.

**Decisão:** armazenar apenas hash Argon2id, com parâmetros calibráveis por ambiente; nunca guardar senha em texto claro ou forma reversível.

**Justificativa:** Argon2id é uma função de derivação de senha resistente a ataques offline e permite calibrar custo de memória e processamento.

**Alternativas consideradas:** texto claro, criptografia reversível ou hash rápido genérico. Descartadas porque não oferecem proteção adequada para armazenamento de senhas.

**Pendente relacionado:** definir parâmetros calibrados e limites operacionais após selecionar a biblioteca e medir no ambiente alvo.

## ADR-006 — JWT curto com refresh rotativo e sessão revogável

**Estado:** Aprovada.

**Decisão:** access JWT inicial de 15 minutos; refresh token de 7 dias, uso único e rotacionado. Persistir somente hash/estado da sessão para logout, revogação e detecção de reutilização. Validar assinatura, algoritmo allowlisted, `iss`, `aud`, `sub`, `iat`, `exp` e `jti`, além do estado do usuário.

**Justificativa:** access tokens curtos limitam a janela de exposição; refresh rotativo permite sessão mais longa com capacidade de revogação. Claims de emissor e audiência evitam aceitar tokens destinados a outro contexto.

**Alternativas consideradas:** access token de longa duração sem estado de revogação ou aceitar qualquer algoritmo declarado no token. Descartadas por aumentarem exposição e risco de validação incorreta.

**Pendências:** escolher o mecanismo de entrega do refresh token conforme o cliente; definir rotação e distribuição de chaves; calibrar rate limiting de login.

## ADR-007 — Secrets externos e logs sanitizados

**Estado:** Aprovada.

**Decisão:** configuração validada via ambiente; nenhum Secret em código, imagem, manifests versionados ou logs. Logs estruturados devem redigir credenciais, tokens, hashes, cabeçalhos de autorização e dados pessoais desnecessários.

**Justificativa:** evita exposição acidental em repositório, artefatos, observabilidade e saída de erros.

**Alternativas consideradas:** Secrets commitados, embutidos na imagem ou registrados para facilitar troubleshooting. Descartadas por ampliarem a superfície de vazamento e persistirem em histórico/artefatos.

**Pendência:** escolher mecanismo concreto de Secrets e políticas de retenção/acesso quando o alvo de deploy for definido.

## ADR-008 — Pool SQLAlchemy por processo com orçamento global

**Estado:** Aprovada.

**Decisão:** baseline de laboratório com `pool_size=5`, `max_overflow=5`, `pool_timeout=30s`, `pool_pre_ping=True` e `pool_recycle` ajustado ao ambiente. Sessões curtas. Calcular conexões máximas por `réplicas × processos × (pool_size + max_overflow)` e manter o total dentro do limite do PostgreSQL, reservando margem operacional.

**Justificativa:** cada processo mantém pool próprio; sem cálculo global, réplicas e workers podem exaurir conexões do banco.

**Alternativas consideradas:** confiar em defaults ou elevar `max_connections` como primeira solução. Descartadas por ocultarem o orçamento real e poderem sobrecarregar o banco. PgBouncer/pooler será avaliado se necessário.

**Pendência:** definir valores finais após conhecer limite do banco, número de workers/réplicas e perfil de carga.

## ADR-009 — Compose antes de Kubernetes

**Estado:** Aprovada.

**Decisão:** usar Docker Compose para desenvolvimento local; só avançar a k3d após cumprir o gate de imagem, CI, migrations, health checks, recursos, Secrets, logs, persistência, backup/restore e rollback definido em `roadmap.md`.

**Justificativa:** Compose permite validar API e banco com baixo custo operacional. O gate evita levar para Kubernetes uma aplicação ainda sem práticas básicas de operação.

**Alternativa considerada:** iniciar diretamente em Kubernetes. Descartada por adicionar complexidade de cluster antes de estabilizar build, configuração e ciclo de banco.

## ADR-010 — Evolução progressiva da infraestrutura e Cloud

**Estado:** Aprovada.

**Decisão:** evoluir de Compose para CI/Trivy, automação Linux/Ansible, observabilidade, k3d e depois Terraform/Cloud. DigitalOcean ou AWS será escolhido posteriormente, com avaliação de custo, desligamento e estado Terraform protegido.

**Justificativa:** permite desenvolver competências em etapas e validar localmente antes de gerar custos de Cloud.

**Alternativa considerada:** provisionar Cloud desde o início. Descartada porque não é necessária para validar a arquitetura inicial e introduz custos e credenciais prematuros.

## Decisões ainda pendentes

- Cliente/interface que consumirá a API e mecanismo de transporte/armazenamento do refresh token.
- Papéis, permissões e matriz de autorização detalhada.
- Parâmetros finais de Argon2id e política de rate limiting.
- Algoritmo e procedimento de rotação/distribuição de chaves JWT.
- Política de retenção, acesso e rotação dos logs.
- Introdução e modelagem de Teams, Services e Audit conforme necessidades dos fluxos.
- Limite de severidade do Trivy que bloqueará CI.
- Provedor Cloud entre DigitalOcean e AWS, topologia, custos e região.
- Número de workers/réplicas e limites finais de pool após ambiente e carga serem conhecidos.
