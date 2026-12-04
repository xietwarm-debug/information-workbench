import { createServer } from 'vite';
const server = await createServer({server:{port:Number(process.env.IW_REVIEW_FRONTEND_PORT || 5173),strictPort:true,host:'127.0.0.1',proxy:{'/api':{target:'http://127.0.0.1:8165',changeOrigin:true}}}});
await server.listen();
