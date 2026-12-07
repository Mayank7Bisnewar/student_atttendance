export const environment = {
  apiBaseUrl: window.location.hostname.endsWith('.devtunnels.ms')
    ? ''
    : `${window.location.protocol}//${window.location.hostname}:8000`,
  firebase: {
    apiKey: 'AIzaSyA9KK7EuM35qE-zTvSARlwU6YypKlkyU88',
    authDomain: 'attendance-project-d8d21.firebaseapp.com',
    projectId: 'attendance-project-d8d21',
    appId: '1:264852720530:web:f1257d90b7a851c51e0f4b',
  },
};
