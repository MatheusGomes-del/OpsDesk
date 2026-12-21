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

**Decisão:** armazenar apenas hash Argon2id via `argon2-cffi` (25.1.0 no ambiente de calibração), com parâmetros configuráveis por ambiente. Defaults calibrados localmente: memória 32.768 KiB, tempo 2, paralelismo 1, hash 32 bytes e salt aleatório 16 bytes. Nunca guardar senha em texto claro ou forma reversível.

**Justificativa:** Argon2id é uma função de derivação de senha resistente a ataques offline e permite calibrar custo de memória e processamento. `argon2-cffi` foi escolhido por oferecer API de alto nível `PasswordHasher`, seleção explícita de `Type.ID`, geração/verificação e `check_needs_rehash`; a linha 23.1+ inclui essas APIs e a versão 25.1.0 foi executada com Python 3.12.3. A biblioteca mantém bindings nativos em pacote separado, instalados junto como dependência transitiva. A documentação da versão 25.1.0 confirma o uso de Argon2id pela API e a detecção de rehash [API oficial](https://argon2-cffi.readthedocs.io/en/25.1.0/api.html), [guia oficial](https://argon2-cffi.readthedocs.io/en/25.1.0/howto.html).

**Alternativas consideradas:** texto claro, criptografia reversível ou hash rápido genérico. Descartadas porque não oferecem proteção adequada para armazenamento de senhas.

**Justificativa da calibração:** no ambiente local (Python 3.12.3, Linux x86_64, Intel Core i5-8265U, 8 CPUs lógicas), 32 MiB/t=2/p=1 mediu mediana de 68,7 ms para hash e 69,2 ms para verify; o RSS de pico cresceu cerca de 31,8 MiB. 19 MiB mediu 32,6/32,3 ms com cerca de 18,9 MiB; 64 MiB mediu 147,7/147,6 ms com cerca de 64 MiB.

Para 32 MiB, p=2 reduziu a mediana isolada para 40,1 ms (hash) e 40,8 ms (verify), aproximadamente 42% abaixo de p=1. O custo de memória por operação permaneceu próximo de 32 MiB: os deltas de RSS medidos foram 32.608 KiB (p=1) e 32.868 KiB (p=2); a pequena diferença de 260 KiB não representa uma diferença material de memória do algoritmo. `parallelism` define lanes de processamento internos, não dobra o `memory_cost` total. O benchmark mediu latência e RSS, mas não mediu CPU-seconds nem carga concorrente: não atribuí um consumo numérico de CPU. p=2 pode usar mais paralelismo de CPU por operação e reduzir a latência quando há núcleos disponíveis. Com várias requisições simultâneas, isso pode aumentar disputa/oversubscription e piorar a latência de cauda; a memória continua aproximadamente N × 32 MiB para N operações simultâneas em ambos os perfis. Mantive p=1 para deixar capacidade de CPU disponível a outras requisições e evitar pagar esse custo sem requisito de latência ou benchmark concorrente que demonstre benefício. p=2 pode ser melhor em um host com folga de CPU, baixa concorrência e prioridade explícita para menor latência de autenticação, após teste de carga com o limite de workers e memória do deployment.

Os valores são baseline de laboratório e devem ser reavaliados sob carga e no hardware de produção. Nenhum benchmark concorrente foi executado nesta entrega.

**Limites operacionais:** memória configurável entre 8 e 262.144 KiB; tempo entre 1 e 6; paralelismo entre 1 e 4; hash de 16 a 64 bytes; salt de 16 a 32 bytes. O orçamento aproximado de memória concorrente é `requisições simultâneas de hash × memory_cost`; não há semáforo/rate limiting nesta etapa, então deployment deve dimensionar concorrência e memória e a etapa de login deverá adicionar proteção contra abuso.

**Benchmark reproduzível:** `.venv/bin/python scripts/benchmark_argon2id.py --memory-kib 19456 32768 65536 --time-cost 2 --parallelism 1 2 --repetitions 10 --warmups 2 --output /tmp/opsdesk-argon2-benchmark.json`. Cada combinação roda em subprocesso próprio. Medição coletada em 2026-12-20; tempos em ms, RSS como incremento aproximado do pico residente do processo sobre o high-water mark anterior ao aquecimento. p95 usa interpolação linear.

| Memória KiB | t | p | Hash mediana / p95 | Verify mediana / p95 | Aumento de RSS de pico |
|---:|---:|---:|---:|---:|---:|
| 19.456 | 2 | 1 | 32,6 / 36,3 | 32,3 / 35,5 | 19.392 KiB |
| 19.456 | 2 | 2 | 21,0 / 22,3 | 20,9 / 22,7 | 19.420 KiB |
| 32.768 | 2 | 1 | 68,7 / 75,9 | 69,2 / 73,8 | 32.608 KiB |
| 32.768 | 2 | 2 | 40,1 / 45,5 | 40,8 / 44,8 | 32.868 KiB |
| 65.536 | 2 | 1 | 147,7 / 168,6 | 147,6 / 160,6 | 65.484 KiB |
| 65.536 | 2 | 2 | 84,6 / 106,1 | 85,5 / 113,8 | 65.640 KiB |

Foram feitas 2 operações de aquecimento e 10 amostras por combinação. A medição de RSS é o high-water mark de `getrusage(RUSAGE_SELF)` num processo Python dedicado por cenário, comparado com a marca antes do aquecimento. Isso inclui o baseline/interpreter e comportamento do allocator; não é medida exata da alocação interna de Argon2. Os valores ajudam a dimensionar, mas não substituem teste concorrente com limites reais do container.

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
