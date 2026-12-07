import { createRoot } from 'react-dom/client';
import { AppearanceProvider, initializeAppearance } from './appearance';
import { App } from './App';
import '@fontsource-variable/ibm-plex-sans/wght.css';
import '@fontsource/ibm-plex-mono/400.css';
import '@fontsource/ibm-plex-mono/500.css';
import './styles.css';

initializeAppearance();
createRoot(document.getElementById('root')!).render(<AppearanceProvider><App /></AppearanceProvider>);
