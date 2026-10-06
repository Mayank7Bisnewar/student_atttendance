export const environment = {
  production: true,
  apiUrl: '/api/v1',
  wsUrl: `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}`,
  appName: 'Autonomous Classroom Attendance System',
  version: '1.0.0'
};
