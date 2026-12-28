# OpsDesk frontend

Frontend React do laboratório OpsDesk, com autenticação integrada ao FastAPI.

## Executar localmente

1. Inicie o FastAPI em `http://127.0.0.1:8000` e o PostgreSQL usado por ele.
2. Na pasta `frontend/`, execute `npm install` e `npm run dev`.
3. Acesse o endereço mostrado pelo Vite e entre com uma conta cadastrada no backend.

O proxy de desenvolvimento do Vite encaminha `/api` para o FastAPI. Para outro ambiente, defina `VITE_API_BASE_URL` com a base da API; essa origem precisa permitir requisições do navegador via CORS.

## Sessão e limitações

O frontend envia `POST /api/v1/auth/login`, consulta `GET /api/v1/auth/me` e encerra a sessão com `POST /api/v1/auth/logout`. O access token fica somente em memória: atualizar ou fechar a página encerra a sessão local. Não há renovação automática. Quando o access token expira, faça login novamente.

O dashboard exibe a identidade retornada pelo backend. As áreas de incidentes e usuários continuam indisponíveis até existirem endpoints próprios.
