import dotenv from 'dotenv';
import { fileURLToPath } from 'node:url';
import { createApp } from './app.js';

dotenv.config({ path: fileURLToPath(new URL('./.env', import.meta.url)), quiet: true });
const port = Number(process.env.PORT || 3000);
createApp().listen(port, '0.0.0.0', () => console.log('Listening on port', port));
