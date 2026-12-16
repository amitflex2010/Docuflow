FROM node:24-alpine
WORKDIR /app
COPY frontend/web/package*.json ./
RUN npm ci
COPY frontend/web/ ./
EXPOSE 5190
CMD ["npm", "run", "dev"]
