import { createApp } from 'vue';
import { createPinia } from 'pinia';
import App from './App.vue';
import router from './router';
import { adoptEmbedTokens } from './embed/embedAuth';

import './styles/variables.css';
import './styles/base.css';
import './styles/layout.css';

adoptEmbedTokens(); // mobile WebView hand-off; must run before the auth store hydrates
const app = createApp(App);
app.use(createPinia());
app.use(router);
app.mount('#app');
